import { Suspense } from "react";
import { VoiceCallClient } from "@/features/voice/components/voice-call-client";

async function VoiceCallLoader({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return <VoiceCallClient token={token} />;
}

export default function VoiceCallPage({ params }: { params: Promise<{ token: string }> }) {
  return (
    <Suspense fallback={null}>
      <VoiceCallLoader params={params} />
    </Suspense>
  );
}
