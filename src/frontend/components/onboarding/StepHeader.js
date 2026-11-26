// Onboarding's step line: "Step 1 of 2" with a two-part bar, and a way out (skip or back).
import Link from "next/link";

export default function StepHeader({ step, link }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <p className="flex items-center gap-3 text-meta text-grey">
        Step {step} of 2
        <span aria-hidden="true" className="flex gap-1">
          {[1, 2].map((n) => (
            <span key={n} className={`h-1 w-8 rounded-sm ${n <= step ? "bg-ink" : "bg-line"}`} />
          ))}
        </span>
      </p>
      <Link href={link.href} className="text-body text-grey underline-offset-4 hover:text-ink hover:underline">
        {link.label}
      </Link>
    </div>
  );
}
