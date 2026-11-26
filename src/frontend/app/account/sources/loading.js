// Shown at once while /account/sources waits for the API.
import { LoadingPage } from "@/components/onboarding/PageStates";

export default function AccountSourcesLoading() {
  return <LoadingPage title="Your sources" status="Loading your sources…" />;
}
