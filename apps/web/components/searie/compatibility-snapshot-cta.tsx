import Link from "next/link";

const buttonClassName =
  "mt-3 inline-flex min-h-10 items-center justify-center rounded-md bg-[#901214] px-5 text-sm font-bold text-white transition hover:bg-[#961116] disabled:cursor-not-allowed disabled:opacity-60";

export function CompatibilitySnapshotCta({
  href,
  onAskSearie,
}: { href: string; onAskSearie?: never } | { href?: never; onAskSearie?: () => void }) {
  return (
    <div className="mt-5 border-t border-[#EABFB9] pt-5">
      <p className="text-sm leading-6 text-[#2d1718]">
        108 astrological elements are used to build your compatibility score - only 9 major
        elements are shown above. Ask SEARIE to get deeper insight into your relationship.
      </p>
      {href ? (
        <Link className={buttonClassName} href={href}>
          Ask Searie
        </Link>
      ) : (
        <button
          className={buttonClassName}
          disabled={!onAskSearie}
          type="button"
          onClick={onAskSearie}
        >
          Ask Searie
        </button>
      )}
    </div>
  );
}
