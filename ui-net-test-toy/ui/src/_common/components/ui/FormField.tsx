import type { ChangeEventHandler, InputHTMLAttributes, ReactNode, Ref, SelectHTMLAttributes } from "react";
import dialogCss from "../../styles/Dialog.module.css";

interface InputFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: ReactNode;
  fieldRef?: Ref<HTMLInputElement>;
}

export function InputField({
  label,
  fieldRef,
  required = false,
  type = "text",
  placeholder = "",
  className = "",
  disabled = false,
  id,
  ...props
}: InputFieldProps) {
  return (
    <div className={dialogCss.fieldGroup}>
      <label className={dialogCss.labelText}>
        {label} {required && <span style={{ color: "var(--btn-delete-bg)" }}>*</span>}
      </label>
      <input
        ref={fieldRef}
        type={type}
        className={`${dialogCss.input} ${className}`}
        placeholder={placeholder}
        required={required}
        disabled={disabled}
        id={id}
        {...props}
      />
    </div>
  );
}

interface SelectOption {
  value: string | number;
  label: ReactNode;
}

interface SelectFieldProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, "onChange"> {
  label: ReactNode;
  onChange: ChangeEventHandler<HTMLSelectElement>;
  options?: SelectOption[];
}

export function SelectField({
  label,
  value,
  onChange,
  options = [],
  required = false,
  className = "",
  disabled = false,
  id,
  ...props
}: SelectFieldProps) {
  return (
    <div className={dialogCss.fieldGroup}>
      <label className={dialogCss.labelText}>
        {label} {required && <span style={{ color: "var(--btn-delete-bg)" }}>*</span>}
      </label>
      <select
        value={value}
        onChange={onChange}
        className={`${dialogCss.select} ${className}`}
        required={required}
        disabled={disabled}
        id={id}
        {...props}
      >
        {options.map((option, index) => (
          <option key={`${option.value}-${index}`} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}
