import { Fragment, type ReactNode } from "react";
import { InfoTip } from "./InfoTip";

export interface DataTableColumn<T> {
  key: string;
  header: string;
  /** 제목 옆 ⓘ에 마우스를 올리면 뜨는 설명 */
  headerTip?: string;
  render: (row: T) => ReactNode;
}

interface DataTableProps<T> {
  rows: T[];
  columns: DataTableColumn<T>[];
  getRowKey: (row: T) => string;
  emptyState?: ReactNode;
  /** 행 바로 아래에 이어 보일 내용. null이면 펼치지 않은 행 */
  renderExpanded?: (row: T) => ReactNode;
  /** 행 바로 아래에 이어 붙일 표 행(<tr>)들. 칸을 윗줄과 맞출 때 쓴다 (12/24) */
  renderExpandedRows?: (row: T) => ReactNode;
  /** 눈에 띄게 할 행 (예: 방금 등록한 규칙) */
  isHighlighted?: (row: T) => boolean;
}

export function DataTable<T>({ rows, columns, getRowKey, emptyState = "데이터가 없습니다.", renderExpanded, renderExpandedRows, isHighlighted }: DataTableProps<T>) {
  if (rows.length === 0) return <div className="table-empty">{emptyState}</div>;

  return (
    <div className="table-scroll" tabIndex={0} role="region" aria-label="데이터 표">
      <table className="data-table">
        <thead><tr>{columns.map((column) => <th key={column.key} scope="col">{column.header}{column.headerTip ? <InfoTip text={column.headerTip} /> : null}</th>)}</tr></thead>
        <tbody>{rows.map((row) => {
          const expanded = renderExpanded?.(row);
          const expandedRows = renderExpandedRows?.(row);
          return <Fragment key={getRowKey(row)}>
            <tr className={expanded || expandedRows ? "is-open" : isHighlighted?.(row) ? "is-highlighted" : undefined}>{columns.map((column) => <td key={column.key}>{column.render(row)}</td>)}</tr>
            {expanded ? <tr className="data-table__expanded"><td colSpan={columns.length}>{expanded}</td></tr> : null}
            {expandedRows ?? null}
          </Fragment>;
        })}</tbody>
      </table>
    </div>
  );
}
