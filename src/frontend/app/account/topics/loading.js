// Shown at once while /account/topics waits for the API.
import { LoadingPage } from "@/components/onboarding/PageStates";

export default function AccountTopicsLoading() {
  return <LoadingPage title="Your topics" status="Loading your topics…" blocks={["h-24", "h-12"]} />;
}
