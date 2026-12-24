import { diffLines } from "diff";

export default function Changes({
  before,
  text,
}: {
  before: string;
  text: string;
}) {
  return diffLines(before, text).map((change, i) => (
    <div
      key={i}
      data-tone={
        change.added ? "positive" : change.removed ? "danger" : "neutral"
      }
    >
      {change.added ? "+ " : change.removed ? "− " : "  "}
      {change.value}
    </div>
  ));
}
