// A topic as a chip to select or follow. An arXiv category also shows its code ("cs.CL"), which
// researchers know it by.
import { Chip } from "@/components/ui";

export default function TopicChip({ topic, pressed, ...props }) {
  return (
    <Chip pressed={pressed} {...props}>
      {topic.name}
      {topic.kind === "category" && <span className="text-meta font-normal opacity-80">{topic.id}</span>}
    </Chip>
  );
}
