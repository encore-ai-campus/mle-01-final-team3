import type { InputHTMLAttributes } from "react";
import { PasswordInput } from "./PasswordInput";

interface TextFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  error?: string;
  hint?: string;
}

export function TextField({ label, error, hint, id, type, ...props }: TextFieldProps) {
  const inputId = id ?? `field-${label}`;
  const inputProps = { id: inputId, "aria-invalid": Boolean(error), "aria-describedby": error ? `${inputId}-error` : undefined, ...props };
  return <div className="field">{hint ? <div className="field__label-row"><label htmlFor={inputId}>{label}</label><span className="field__hint">{hint}</span></div> : <label htmlFor={inputId}>{label}</label>}{type === "password" ? <PasswordInput {...inputProps} /> : <input type={type} {...inputProps} />}{error ? <small id={`${inputId}-error`} className="field__error" role="alert">{error}</small> : null}</div>;
}
