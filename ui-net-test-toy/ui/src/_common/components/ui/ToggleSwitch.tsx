// src/components/ToggleSwitch.jsx
import type { ChangeEventHandler, ReactNode } from "react";

// Styling
import styles from "./ToggleSwitch.module.css";

interface ToggleSwitchProps {
  labelLeft?: ReactNode;
  labelRight?: ReactNode;
  checked: boolean;
  onChange: ChangeEventHandler<HTMLInputElement>;
  id?: string;
}

export default function ToggleSwitch({ labelLeft, labelRight, checked, onChange, id }: ToggleSwitchProps) {
  return (
    <div className={styles.toggleContainer}>
      <span className={styles.label}>{labelLeft}</span>
      <label className={styles.switch} htmlFor={id}>
        <input id={id} type="checkbox" checked={checked} onChange={onChange} />
        <span className={styles.slider}></span>
      </label>
      <span className={styles.label}>{labelRight}</span>
    </div>
  );
}
