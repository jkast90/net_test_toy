import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import DataTable from "./DataTable";

interface Row {
  name: string;
  count: number;
  note?: string | null;
}

describe("DataTable", () => {
  it("shows the empty message without rows", () => {
    render(<DataTable<Row> data={[]} columns={[{ key: "name", header: "Name" }]} emptyMessage="Nothing here" />);
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
  });

  it("renders plain fields, custom renderers and skips empty values", () => {
    render(
      <DataTable<Row>
        data={[{ name: "a", count: 3, note: null }]}
        columns={[
          { key: "name", header: "Name" },
          { key: "count", header: "Count" },
          { key: "note", header: "Note" },
          { key: "custom", header: "Custom", render: (row) => `${row.name}!` },
        ]}
      />,
    );
    expect(screen.getByText("a")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("a!")).toBeInTheDocument();
    expect(screen.getAllByRole("cell")[2]).toBeEmptyDOMElement();
  });
});
