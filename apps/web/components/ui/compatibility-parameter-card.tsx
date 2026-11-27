import {
  getCompatibilityCategory,
  getScoreOnTen,
  isNumericCompatibilityValue,
} from "@/components/ui/compatibility-score";
import { cn } from "@/lib/cn";

function LockedParameterValue({ value }: { value: string }) {
  return (
    <div className="relative isolate overflow-hidden rounded-lg border border-[rgba(144,18,20,0.12)] bg-[linear-gradient(135deg,rgba(144,18,20,0.94)_0%,rgba(127,83,62,0.96)_100%)] px-3 py-3 text-white">
      <span className="block select-none blur-md opacity-80">{value}</span>
      <div className="absolute inset-0 bg-[linear-gradient(180deg,rgba(12,13,10,0.08)_0%,rgba(12,13,10,0.62)_100%)]" />
      <div className="absolute inset-x-3 top-1/2 -translate-y-1/2 rounded-lg border border-[rgba(245,213,200,0.28)] bg-[rgba(12,13,10,0.72)] px-3 py-2 text-center backdrop-blur-sm">
        <p className="text-[10px] font-semibold uppercase tracking-[0.22em] text-[rgba(245,213,200,0.98)]">
          Locked Insight
        </p>
      </div>
    </div>
  );
}

export function CompatibilityParameterCard({
  label,
  locked,
  value,
}: {
  label: string;
  locked: boolean;
  value: string;
}) {
  const score = !locked && isNumericCompatibilityValue(value) ? Number(value) : null;
  const unavailable = !locked && value.trim().toLowerCase() === "not available";

  return (
    <div className="rounded-lg border border-[#EABFB9] bg-[#fffafa] p-4">
      {score !== null || unavailable ? (
        <div
          className={cn(
            "grid items-center gap-3",
            unavailable
              ? "grid-cols-[minmax(0,1fr)_auto]"
              : "grid-cols-[minmax(min-content,max-content)_minmax(0,1fr)_auto]",
          )}
        >
          <div className="flex items-center gap-2">
            <span
              aria-hidden="true"
              className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#EABFB9] text-xs text-[#901214]"
            >
              ♥
            </span>
            <span className="text-xs font-semibold text-[#2d1718]">
              {label}
            </span>
          </div>
          {score !== null && (
            <div aria-hidden="true" className="h-1.5 overflow-hidden rounded-full bg-[#EABFB9]">
              <div
                className="h-full rounded-full bg-[#A22E34]"
                style={{ width: `${Math.max(4, (getScoreOnTen(score) / 10) * 100)}%` }}
              />
            </div>
          )}
          <span className="whitespace-nowrap text-right text-xs font-bold text-[#2d1718]">
            {score === null ? "Not Available" : getCompatibilityCategory(score)}
          </span>
        </div>
      ) : (
        <>
          <dt className="text-[11px] font-bold uppercase tracking-[0.18em] text-[#7F533E]">
            {label}
          </dt>
          <dd className="mt-3 min-h-12 text-sm font-semibold leading-6 text-[#2d1718]">
            {locked ? <LockedParameterValue value={value} /> : value}
          </dd>
        </>
      )}
    </div>
  );
}
