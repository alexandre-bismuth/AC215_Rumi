// Shown at once while /welcome waits for the API.
import { LoadingPage } from "@/components/onboarding/PageStates";

export default function WelcomeLoading() {
  return <LoadingPage title="Show Rumi what you work on" status="Loading your sources…" />;
}
