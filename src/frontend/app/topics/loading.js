// Shown at once while /topics waits for the API.
import { LoadingPage } from "@/components/onboarding/PageStates";

export default function TopicsLoading() {
  return <LoadingPage title="Topics" status="Loading topics…" blocks={["h-20", "h-12", "h-64"]} />;
}
