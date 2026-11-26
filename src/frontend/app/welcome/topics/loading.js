// Shown at once while step 2 waits for its suggestions, which can take a few seconds.
import { LoadingPage } from "@/components/onboarding/PageStates";

export default function WelcomeTopicsLoading() {
  return (
    <LoadingPage
      title="Pick what to follow"
      status="Reading your work to suggest topics…"
      blocks={["h-24", "h-24", "h-24", "h-12"]}
    />
  );
}
