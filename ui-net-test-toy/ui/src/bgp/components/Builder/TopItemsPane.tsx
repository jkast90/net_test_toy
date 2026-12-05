import DataTable, { type Column } from "../../../_common/components/DataTable";

interface TopItemsPaneProps<T extends object> {
  data: T[];
  columns: Column<T>[];
  emptyMessage?: string;
}

/**
 * Reusable pane for displaying "Top N" items
 * Consolidates TopTalkersPane and TopConversationsPane
 */
function TopItemsPane<T extends object>({ data, columns, emptyMessage = "No data available" }: TopItemsPaneProps<T>) {
  return <DataTable data={data} columns={columns} emptyMessage={emptyMessage} />;
}

export default TopItemsPane;
