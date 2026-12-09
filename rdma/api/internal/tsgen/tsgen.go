// Package tsgen generates the TypeScript wire types from the Go structs.
//
// The Go definitions in internal/lab are the source of truth: they are what
// actually marshals onto the wire, so a TypeScript file written by hand can
// only ever be a second opinion about them. Rather than keeping the two in
// step by discipline, this reads the Go AST and emits the TypeScript.
//
// Only the wire shape is generated. Anything the UI adds on top — display
// labels, hints, orderings — lives in a hand-written file that imports from
// the generated one, so regenerating never destroys prose.
package tsgen

import (
	"bytes"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
)

// Type is one generated declaration: either a struct that becomes an
// interface, or a named string type that becomes a union.
type Type struct {
	Name    string
	Doc     string
	Fields  []Field  // struct
	Members []string // string enum
}

// Field is one struct field with its JSON name resolved.
type Field struct {
	JSONName string
	TSType   string
	Optional bool
	Doc      string
}

// Parse reads every .go file in dir and returns the exported types that
// carry JSON tags, plus any named string types with constant members.
func Parse(dir string) ([]Type, error) {
	fset := token.NewFileSet()
	pkgs, err := parser.ParseDir(fset, dir, func(fi fs.FileInfo) bool {
		// Test files describe test fixtures, not the wire.
		return !strings.HasSuffix(fi.Name(), "_test.go")
	}, parser.ParseComments)
	if err != nil {
		return nil, fmt.Errorf("parsing %s: %w", dir, err)
	}

	var structs []Type
	enums := map[string]*Type{}
	// Order enum members by source position so the union reads the way the
	// Go const block does, rather than alphabetically.
	enumMembers := map[string][]memberAt{}

	for _, pkg := range pkgs {
		for _, file := range pkg.Files {
			for _, decl := range file.Decls {
				gd, ok := decl.(*ast.GenDecl)
				if !ok {
					continue
				}
				switch gd.Tok {
				case token.TYPE:
					for _, spec := range gd.Specs {
						ts, ok := spec.(*ast.TypeSpec)
						if !ok || !ts.Name.IsExported() {
							continue
						}
						doc := docText(gd.Doc, ts.Doc)
						switch t := ts.Type.(type) {
						case *ast.StructType:
							if f := structFields(t); len(f) > 0 {
								structs = append(structs, Type{Name: ts.Name.Name, Doc: doc, Fields: f})
							}
						case *ast.Ident:
							if t.Name == "string" {
								enums[ts.Name.Name] = &Type{Name: ts.Name.Name, Doc: doc}
							}
						}
					}
				case token.CONST:
					collectEnumMembers(gd, enumMembers, fset)
				}
			}
		}
	}

	var out []Type
	for _, s := range structs {
		out = append(out, s)
	}
	for name, e := range enums {
		ms := enumMembers[name]
		if len(ms) == 0 {
			continue // a named string with no constants tells the UI nothing
		}
		sort.Slice(ms, func(i, j int) bool { return ms[i].pos < ms[j].pos })
		for _, m := range ms {
			e.Members = append(e.Members, m.value)
		}
		out = append(out, *e)
	}

	// Stable output: the file must not churn between runs.
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out, nil
}

type memberAt struct {
	value string
	pos   token.Pos
}

// collectEnumMembers records `const X Foo = "bar"` entries against Foo.
func collectEnumMembers(gd *ast.GenDecl, into map[string][]memberAt, _ *token.FileSet) {
	for _, spec := range gd.Specs {
		vs, ok := spec.(*ast.ValueSpec)
		if !ok || vs.Type == nil {
			continue
		}
		ident, ok := vs.Type.(*ast.Ident)
		if !ok {
			continue
		}
		for _, v := range vs.Values {
			bl, ok := v.(*ast.BasicLit)
			if !ok || bl.Kind != token.STRING {
				continue
			}
			s, err := strconv.Unquote(bl.Value)
			if err != nil {
				continue
			}
			into[ident.Name] = append(into[ident.Name], memberAt{value: s, pos: bl.Pos()})
		}
	}
}

// structFields resolves each field's JSON name, optionality and TS type.
// Fields tagged `json:"-"` and unexported fields never reach the wire.
func structFields(st *ast.StructType) []Field {
	var out []Field
	for _, f := range st.Fields.List {
		if f.Tag == nil {
			continue
		}
		tag, err := strconv.Unquote(f.Tag.Value)
		if err != nil {
			continue
		}
		jsonTag := reflectTag(tag, "json")
		if jsonTag == "" || jsonTag == "-" {
			continue
		}
		parts := strings.Split(jsonTag, ",")
		name := parts[0]
		if name == "" || len(f.Names) == 0 || !f.Names[0].IsExported() {
			continue
		}
		// omitempty means the field can be absent from the JSON, so the
		// TypeScript must admit undefined. A pointer can also be null.
		optional := false
		for _, p := range parts[1:] {
			if p == "omitempty" {
				optional = true
			}
		}
		ts, pointer := tsType(f.Type)
		// A pointer marshals as null when nil, so the field can be absent
		// in practice. Slices and maps without omitempty always emit their
		// key — Go writes null rather than dropping it — so they stay
		// required and the UI can index them without a guard.
		if pointer {
			optional = true
		}
		out = append(out, Field{
			JSONName: name,
			TSType:   ts,
			Optional: optional,
			Doc:      docText(f.Doc, nil),
		})
	}
	return out
}

// reflectTag pulls one key out of a struct tag without importing reflect's
// StructTag, which needs a reflect.Value we do not have here.
func reflectTag(tag, key string) string {
	for tag != "" {
		i := 0
		for i < len(tag) && tag[i] == ' ' {
			i++
		}
		tag = tag[i:]
		if tag == "" {
			break
		}
		i = 0
		for i < len(tag) && tag[i] > ' ' && tag[i] != ':' && tag[i] != '"' {
			i++
		}
		if i == 0 || i+1 >= len(tag) || tag[i] != ':' || tag[i+1] != '"' {
			break
		}
		name := tag[:i]
		tag = tag[i+1:]
		i = 1
		for i < len(tag) && tag[i] != '"' {
			if tag[i] == '\\' {
				i++
			}
			i++
		}
		if i >= len(tag) {
			break
		}
		qvalue := tag[:i+1]
		tag = tag[i+1:]
		if name == key {
			v, err := strconv.Unquote(qvalue)
			if err != nil {
				return ""
			}
			return v
		}
	}
	return ""
}

// tsType maps a Go type to TypeScript. The second return reports whether
// the Go type is a pointer, which is the only case that makes a field
// genuinely optional independently of its json tag.
func tsType(e ast.Expr) (string, bool) {
	switch t := e.(type) {
	case *ast.Ident:
		switch t.Name {
		case "string":
			return "string", false
		case "bool":
			return "boolean", false
		case "int", "int8", "int16", "int32", "int64",
			"uint", "uint8", "uint16", "uint32", "uint64",
			"float32", "float64":
			return "number", false
		case "any":
			return "unknown", false
		default:
			// A named type from this package — assume it is generated too.
			return t.Name, false
		}
	case *ast.StarExpr:
		inner, _ := tsType(t.X)
		return inner, true
	case *ast.ArrayType:
		// []byte marshals to a base64 string, not an array of numbers.
		if id, ok := t.Elt.(*ast.Ident); ok && id.Name == "byte" {
			return "string", false
		}
		inner, _ := tsType(t.Elt)
		return inner + "[]", false
	case *ast.MapType:
		k, _ := tsType(t.Key)
		v, _ := tsType(t.Value)
		if k != "string" && k != "number" {
			k = "string"
		}
		return fmt.Sprintf("Record<%s, %s>", k, v), false
	case *ast.SelectorExpr:
		// time.Time marshals as an RFC3339 string.
		if x, ok := t.X.(*ast.Ident); ok && x.Name == "time" && t.Sel.Name == "Time" {
			return "string", false
		}
		return "unknown", false
	case *ast.InterfaceType:
		return "unknown", false
	}
	return "unknown", false
}

// docText renders a doc comment as plain lines, preferring the first
// non-nil group.
func docText(groups ...*ast.CommentGroup) string {
	for _, g := range groups {
		if g == nil {
			continue
		}
		var lines []string
		for _, c := range g.List {
			s := strings.TrimPrefix(c.Text, "//")
			s = strings.TrimPrefix(s, " ")
			lines = append(lines, s)
		}
		return strings.TrimRight(strings.Join(lines, "\n"), "\n")
	}
	return ""
}

// Render emits the TypeScript file.
func Render(types []Type, srcDir string) []byte {
	var b bytes.Buffer

	fmt.Fprintf(&b, `// Code generated by "make rdma-types" from %s. DO NOT EDIT.
//
// The Go structs are the source of truth for the wire format: they are what
// actually marshals onto it. Change them and re-run "make rdma-types"; editing
// this file by hand is undone by the next generation.
//
// UI-only additions — display labels, hints, orderings — belong in
// ./labels.ts, which imports from here and is never generated.

`, filepath.ToSlash(srcDir))

	for _, t := range types {
		if t.Doc != "" {
			writeDoc(&b, t.Doc, "")
		}
		if len(t.Members) > 0 {
			fmt.Fprintf(&b, "export type %s =\n", t.Name)
			for i, m := range t.Members {
				end := ";"
				if i < len(t.Members)-1 {
					end = ""
				}
				fmt.Fprintf(&b, "  | '%s'%s\n", m, end)
			}
			b.WriteString("\n")
			continue
		}

		fmt.Fprintf(&b, "export interface %s {\n", t.Name)
		for _, f := range t.Fields {
			if f.Doc != "" {
				writeDoc(&b, f.Doc, "  ")
			}
			opt := ""
			if f.Optional {
				opt = "?"
			}
			fmt.Fprintf(&b, "  %s%s: %s;\n", f.JSONName, opt, f.TSType)
		}
		b.WriteString("}\n\n")

		// Request types describe what the caller sends, and Go fills in a
		// zero value for anything omitted (server/client default to the
		// first two endpoints, 0 means "perftest default"). A caller that
		// wants those defaults sends a partial object, so the generated
		// interface alone would reject legitimate requests.
		if strings.HasSuffix(t.Name, "Request") {
			fmt.Fprintf(&b, "/** %s with every defaulted field omitted — what a caller may send. */\n", t.Name)
			fmt.Fprintf(&b, "export type %sInput = Partial<%s>;\n\n", t.Name, t.Name)
		}
	}

	return append(bytes.TrimRight(b.Bytes(), "\n"), '\n')
}

func writeDoc(b *bytes.Buffer, doc, indent string) {
	lines := strings.Split(doc, "\n")
	if len(lines) == 1 {
		fmt.Fprintf(b, "%s/** %s */\n", indent, lines[0])
		return
	}
	fmt.Fprintf(b, "%s/**\n", indent)
	for _, l := range lines {
		if l == "" {
			fmt.Fprintf(b, "%s *\n", indent)
		} else {
			fmt.Fprintf(b, "%s * %s\n", indent, l)
		}
	}
	fmt.Fprintf(b, "%s */\n", indent)
}
