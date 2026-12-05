import React from "react";
import styles from "./DataTable.module.css";

export interface Column<T> {
  key: string;
  header: string;
  render?: (item: T) => React.ReactNode;
  width?: string;
}

interface DataTableProps<T> {
  data: T[];
  columns: Column<T>[];
  emptyMessage?: string;
  className?: string;
}

/** Plain display of a field that a column has no render function for. */
function cellValue(item: object, key: string): React.ReactNode {
  const value: unknown = (item as Record<string, unknown>)[key];
  if (typeof value === "string" || typeof value === "number") return value;
  if (value === null || value === undefined || typeof value === "boolean") return null;
  return String(value);
}

export function DataTable<T extends object>({
  data,
  columns,
  emptyMessage = "No data available",
  className = "",
}: DataTableProps<T>) {
  if (data.length === 0) {
    return (
      <div className={styles.emptyState}>
        <p>{emptyMessage}</p>
      </div>
    );
  }

  return (
    <div className={`${styles.tableContainer} ${className}`}>
      <table className={styles.table}>
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.key} style={{ width: column.width }}>
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.map((item, index) => (
            <tr key={index}>
              {columns.map((column) => (
                <td key={column.key}>{column.render ? column.render(item) : cellValue(item, column.key)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default DataTable;
