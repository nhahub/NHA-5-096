import Image from "next/image";
import nexusMark from "@/assets/nexus-mark.png";
import { cn } from "@/lib/utils";

// The NEXUS mark: one continuous "N" that starts at a contact node (bottom left) and runs up to a map pin
// (top right). The image has a transparent background, so it works on light and dark surfaces.
export function LogoMark({ className }: { className?: string }) {
  return (
    <Image
      src={nexusMark}
      alt=""
      aria-hidden="true"
      priority
      className={cn("size-8 shrink-0 object-contain", className)}
    />
  );
}
