import peak from "../peak.webp";
import peakSmall from "../peak-small.webp";
import disco from "./disco.webp";
import discoSmall from "./disco-small.webp";
import jungle from "./jungle.webp";
import jungleSmall from "./jungle-small.webp";
import train from "./train.webp";
import trainSmall from "./train-small.webp";
import whale from "./whale.webp";
import whaleSmall from "./whale-small.webp";
import "./artwork.css";

// Each print at full size and at the width a phone shows it, which a phone downloads instead.
const prints = [
  [jungle, jungleSmall],
  [disco, discoSmall],
  [whale, whaleSmall],
  [peak, peakSmall],
  [train, trainSmall],
];

export function SessionArtwork({ sessionKey }: { sessionKey: string }) {
  // ISO calendar dates parse at UTC midnight, so daylight saving never skips a print.
  const day = Date.parse(sessionKey) / 86_400_000;
  const [large, small] = prints[day % prints.length];
  return (
    <div className="session-artwork">
      <img
        alt=""
        src={large}
        srcSet={`${small} 1536w, ${large} 2172w`}
        sizes="(max-width: 620px) 500px, 100vw"
      />
    </div>
  );
}
