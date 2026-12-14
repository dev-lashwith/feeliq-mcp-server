"use client";

import React, { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "./Button";

export type SortDirection = "asc" | "desc";

export interface DataTableColumn<T> {
  key: string;
  header: React.ReactNode;
  render?: (row: T, index: number) => React.ReactNode;
  accessor?: (row: T) => string | number | boolean | null | undefined;
  sortable?: boolean;
  align?: "left" | "center" | "right";
  width?: string;
  className?: string;
}

export interface DataTableProps<T> {
  columns: DataTableColumn<T>[];
  rows: T[];
  rowKey?: keyof T | ((row: T, index: number) => string | number);
  loading?: boolean;
  compact?: boolean;
  page?: number;
  pageSize?: number;
  totalCount?: number;
  onPageChange?: (page: number) => void;
  sortBy?: string;
  sortDirection?: SortDirection;
  onSortChange?: (key: string, direction: SortDirection) => void;
  onRowClick?: (row: T) => void;
  emptyTitle?: string;
  emptyDescription?: string;
  emptyAction?: React.ReactNode;
  className?: string;
}

function compareValues(a: unknown, b: unknown): number {
  if (a == null && b == null) return 0;
  if (a == null) return -1;
  if (b == null) return 1;
  if (typeof a === "number" && typeof b === "number") return a - b;
  if (typeof a === "boolean" && typeof b === "boolean") return Number(a) - Number(b);
  return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
}

function resolveRowKey<T>(
  row: T,
  index: number,
  rowKey?: keyof T | ((row: T, index: number) => string | number)
): string | number {
  if (typeof rowKey === "function") return rowKey(row, index);
  if (rowKey && typeof row === "object" && row !== null && rowKey in row) {
    return String((row as Record<string, unknown>)[String(rowKey)]);
  }
  if (typeof row === "object" && row !== null && "id" in row) {
    const idVal = (row as Record<string, unknown>).id;
    if (typeof idVal === "string" || typeof idVal === "number") return idVal;
  }
  return index;
}

/**
 * Sortable, paginated data table with accessible headers and empty/loading states.
 */
export function DataTable<T>({
  columns,
  rows,
  rowKey,
  loading = false,
  compact = false,
  page: controlledPage,
  pageSize,
  totalCount,
  onPageChange,
  sortBy: controlledSortBy,
  sortDirection: controlledSortDir,
  onSortChange,
  onRowClick,
  emptyTitle = "No records found",
  emptyDescription,
  emptyAction,
  className = "",
}: DataTableProps<T>) {
  const [internalPage, setInternalPage] = useState(1);
  const [internalSort, setInternalSort] = useState<{ key: string; dir: SortDirection } | null>(null);

  const activeSortBy = controlledSortBy ?? internalSort?.key;
  const activeSortDir = controlledSortDir ?? internalSort?.dir ?? "asc";
  const currentPage = controlledPage ?? internalPage;

  const sortedRows = useMemo(() => {
    if (!activeSortBy || onSortChange) return rows;
    const col = columns.find((c) => c.key === activeSortBy);
    if (!col) return rows;
    const getVal = col.accessor ?? ((r: T) => (r as Record<string, unknown>)[col.key]);
    return [...rows].sort((a, b) => {
      const cmp = compareValues(getVal(a), getVal(b));
      return activeSortDir === "asc" ? cmp : -cmp;
    });
  }, [rows, columns, activeSortBy, activeSortDir, onSortChange]);

  const effectiveTotal = totalCount ?? sortedRows.length;
  const totalPages = pageSize && pageSize > 0 ? Math.max(1, Math.ceil(effectiveTotal / pageSize)) : 1;
  const safePage = Math.min(Math.max(1, currentPage), totalPages);

  const visibleRows = useMemo(() => {
    if (!pageSize || pageSize <= 0 || onPageChange) return sortedRows;
    const start = (safePage - 1) * pageSize;
    return sortedRows.slice(start, start + pageSize);
  }, [sortedRows, pageSize, safePage, onPageChange]);

  const handleSortClick = (key: string) => {
    const nextDir: SortDirection =
      activeSortBy === key && activeSortDir === "asc" ? "desc" : "asc";
    if (onSortChange) {
      onSortChange(key, nextDir);
    } else {
      setInternalSort({ key, dir: nextDir });
    }
  };

  const handlePageSelect = (nextPage: number) => {
    if (onPageChange) {
      onPageChange(nextPage);
    } else {
      setInternalPage(nextPage);
    }
  };

  const showPagination = Boolean(pageSize && pageSize > 0 && (totalPages > 1 || effectiveTotal > 0));

  return (
    <div className={`fq-table-wrap ${className}`.trim()}>
      <div className="fq-table-scroll">
        <table className={`fq-table ${compact ? "fq-table-compact" : ""}`.trim()}>
          <thead>
            <tr>
              {columns.map((col) => {
                const isSorted = activeSortBy === col.key;
                const ariaSort = col.sortable
                  ? isSorted
                    ? activeSortDir === "asc"
                      ? "ascending"
                      : "descending"
                    : "none"
                  : undefined;
                return (
                  <th
                    key={col.key}
                    scope="col"
                    aria-sort={ariaSort}
                    style={{ textAlign: col.align ?? "left", width: col.width }}
                    className={col.className}
                  >
                    {col.sortable ? (
                      <button
                        type="button"
                        className="fq-sort-btn"
                        onClick={() => handleSortClick(col.key)}
                      >
                        <span>{col.header}</span>
                        {isSorted ? (
                          activeSortDir === "asc" ? (
                            <ArrowUp size={13} aria-hidden="true" />
                          ) : (
                            <ArrowDown size={13} aria-hidden="true" />
                          )
                        ) : (
                          <ArrowUpDown size={13} style={{ opacity: 0.45 }} aria-hidden="true" />
                        )}
                      </button>
                    ) : (
                      col.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={columns.length} className="fq-table-empty">
                  Loading records...
                </td>
              </tr>
            ) : visibleRows.length === 0 ? (
              <tr>
                <td colSpan={columns.length} className="fq-table-empty">
                  <div style={{ fontWeight: 600, color: "var(--color-ink)" }}>{emptyTitle}</div>
                  {emptyDescription ? (
                    <div style={{ marginTop: 4, fontSize: 12.5 }}>{emptyDescription}</div>
                  ) : null}
                  {emptyAction ? <div style={{ marginTop: 12 }}>{emptyAction}</div> : null}
                </td>
              </tr>
            ) : (
              visibleRows.map((row, idx) => (
                <tr
                  key={resolveRowKey(row, idx, rowKey)}
                  className={onRowClick ? "fq-table-clickable" : undefined}
                  onClick={onRowClick ? () => onRowClick(row) : undefined}
                >
                  {columns.map((col) => {
                    const cellContent = col.render
                      ? col.render(row, idx)
                      : col.accessor
                        ? String(col.accessor(row) ?? "—")
                        : String((row as Record<string, unknown>)[col.key] ?? "—");
                    return (
                      <td
                        key={col.key}
                        style={{ textAlign: col.align ?? "left" }}
                        className={col.className}
                      >
                        {cellContent}
                      </td>
                    );
                  })}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {showPagination ? (
        <div className="fq-table-pagination">
          <span className="fq-tabular">
            Page {safePage} of {totalPages} ({effectiveTotal} total)
          </span>
          <div style={{ display: "inline-flex", gap: 6 }}>
            <Button
              variant="secondary"
              size="sm"
              disabled={safePage <= 1 || loading}
              onClick={() => handlePageSelect(safePage - 1)}
              leftIcon={<ChevronLeft size={14} aria-hidden="true" />}
            >
              Prev
            </Button>
            <Button
              variant="secondary"
              size="sm"
              disabled={safePage >= totalPages || loading}
              onClick={() => handlePageSelect(safePage + 1)}
              rightIcon={<ChevronRight size={14} aria-hidden="true" />}
            >
              Next
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
