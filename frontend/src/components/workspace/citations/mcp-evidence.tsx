import { useState } from "react";

import { Button } from "@/components/ui/button";
import { type McpSource } from "@/core/citations/mcp";
import { type McpScope, useMcpDetail } from "@/core/citations/mcp-queries";
import { useI18n } from "@/core/i18n/hooks";
import { type Translations } from "@/core/i18n/locales/types";

type Labels = Translations["citations"]["mcp"];
const previewSize = 10;
const maxExpandedRows = 100;
const textPreviewSize = 500;

// A table is lossless only when each row has the same ordered fields.
// Mixed layouts and very wide rows get individually expandable trees.
function columnsFor(rows: unknown[]) {
  const first = rows[0];
  if (!(first instanceof Map)) return null;
  const fields: string[] = [...first.keys()];
  if (fields.length === 0 || fields.length > 8) return null;
  return rows.every((row) => {
    if (!(row instanceof Map)) return false;
    const keys: string[] = [...row.keys()];
    return (
      keys.length === fields.length &&
      keys.every((field, index) => field === fields[index])
    );
  })
    ? fields
    : null;
}

function Value({
  value,
  labels,
  root = false,
}: {
  value: unknown;
  labels: Labels;
  root?: boolean;
}) {
  const [all, setAll] = useState(false);
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState(root);
  if (!(value instanceof Map) && !Array.isArray(value)) {
    if (typeof value === "string" && value.length > textPreviewSize) {
      const preview = value
        .slice(0, textPreviewSize)
        .replace(/[\uD800-\uDBFF]$/, "");
      return (
        <div className="[overflow-wrap:anywhere] whitespace-pre-wrap">
          <span>{'"' + (all ? value : preview + "…") + '"'}</span>{" "}
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-expanded={all}
            onClick={() => setAll(!all)}
          >
            {all ? labels.less : labels.fullText}
          </Button>
        </div>
      );
    }
    return (
      <span className="[overflow-wrap:anywhere] whitespace-pre-wrap">
        {typeof value === "string" ? '"' + value + '"' : String(value)}
      </span>
    );
  }
  const array = Array.isArray(value);
  const count = array ? value.length : value.size;
  if (count === 0) return <code>{array ? "[]" : "{}"}</code>;
  const paged = count > maxExpandedRows;
  const start = paged ? page * previewSize : 0;
  const limit = Math.min(count, !paged && all ? count : start + previewSize);
  const columns = open && array ? columnsFor(value) : null;
  const rows: [string | number, unknown][] = [];
  if (open && !columns) {
    if (array) {
      for (let index = start; index < limit; index++)
        rows.push([index, value[index]]);
    } else {
      let index = 0;
      for (const entry of value.entries()) {
        if (index >= limit) break;
        if (index++ >= start) rows.push(entry);
      }
    }
  }
  const body = open && (
    <div className="min-w-0 space-y-2">
      {array && columns ? (
        <div
          className="max-w-full overflow-x-auto rounded-md border"
          tabIndex={0}
        >
          <table className="w-full text-left text-sm">
            <thead className="bg-muted">
              <tr>
                {columns.map((key) => (
                  <th
                    key={key}
                    className="min-w-32 p-2 font-medium [overflow-wrap:anywhere] whitespace-pre-wrap"
                  >
                    {key}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(value as Map<string, unknown>[])
                .slice(start, limit)
                .map((row, index) => (
                  <tr className="border-t align-top" key={start + index}>
                    {columns.map((key) => (
                      <td key={key} className="min-w-32 p-2">
                        <Value value={row.get(key)} labels={labels} />
                      </td>
                    ))}
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      ) : (
        <dl className="min-w-0 divide-y rounded-md border px-3">
          {rows.map(([name, child]) => (
            <div key={name} className="min-w-0 space-y-1 py-2">
              <dt className="text-muted-foreground font-mono [overflow-wrap:anywhere] whitespace-pre-wrap">
                {array ? "[" + name + "]" : name}
              </dt>
              <dd className="min-w-0">
                <Value value={child} labels={labels} />
              </dd>
            </div>
          ))}
        </dl>
      )}
      {paged ? (
        <div className="flex flex-wrap items-center gap-1 text-sm">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={start === 0}
            onClick={() => setPage(page - 1)}
          >
            {labels.previousPage}
          </Button>
          <span aria-live="polite" className="tabular-nums">
            {start + 1}–{limit} / {count}
          </span>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={limit >= count}
            onClick={() => setPage(page + 1)}
          >
            {labels.nextPage}
          </Button>
        </div>
      ) : (
        count > previewSize && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setAll(!all)}
          >
            {all ? labels.less : labels.expand} ({count})
          </Button>
        )
      )}
    </div>
  );
  return root ? (
    body
  ) : (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="cursor-pointer font-mono">
        {array ? "[" + count + "]" : "{" + count + "}"}
      </summary>
      {body}
    </details>
  );
}

export function McpMetadata({ source }: { source: McpSource }) {
  const { locale, t } = useI18n();
  const labels = t.citations.mcp;
  const date = new Date(source.queried_at);
  return (
    <div className="space-y-1 text-sm [overflow-wrap:anywhere]">
      <p className="text-muted-foreground">{labels.data}</p>
      {source.title && <p className="font-medium">{source.title}</p>}
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
        <dt className="text-muted-foreground">{labels.server}</dt>
        <dd>{source.server}</dd>
        <dt className="text-muted-foreground">{labels.tool}</dt>
        <dd className="font-mono">{source.tool}</dd>
        <dt className="text-muted-foreground">{labels.time}</dt>
        <dd>
          <time dateTime={source.queried_at}>
            {Number.isNaN(date.valueOf())
              ? source.queried_at
              : date.toLocaleString(locale)}
          </time>
        </dd>
      </dl>
    </div>
  );
}

export function McpEvidence({
  scope,
  source,
  messageId,
}: {
  scope: McpScope;
  source: McpSource;
  messageId: string;
}) {
  const { t } = useI18n();
  const labels = t.citations.mcp;
  const { data, isError, refetch, isFetchedAfterMount, isFetching } =
    useMcpDetail(scope, messageId, source.id);
  if (isError)
    return (
      <div role="status">
        {t.citations.sourceUnavailable}{" "}
        <Button
          size="sm"
          variant="outline"
          type="button"
          onClick={() => void refetch()}
        >
          {labels.retry}
        </Button>
      </div>
    );
  // A cached response predating this mount cannot establish continued access.
  if (!data || !isFetchedAfterMount || isFetching)
    return <p role="status">{labels.loading}</p>;
  return (
    <div className="min-w-0 space-y-3 text-sm">
      <div className="text-muted-foreground flex flex-wrap gap-2 empty:hidden">
        {data.truncated && <span>{labels.truncated}</span>}
        {data.redacted && <span>{labels.redacted}</span>}
        {data.model_visibility === "partial" && <span>{labels.partial}</span>}
      </div>
      <details>
        <summary className="cursor-pointer py-1 font-medium">
          {labels.args}
        </summary>
        <Value root labels={labels} value={data.arguments} />
      </details>
      {data.result !== null && (
        <details open>
          <summary className="cursor-pointer py-1 font-medium">
            {labels.result}
          </summary>
          <Value root labels={labels} value={data.result} />
        </details>
      )}
      {(data.content.length > 0 || data.result === null) && (
        <details open={data.result === null}>
          <summary className="cursor-pointer py-1 font-medium">
            {labels.content}
          </summary>
          <Value root labels={labels} value={data.content} />
        </details>
      )}
    </div>
  );
}
