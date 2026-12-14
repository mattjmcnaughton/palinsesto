import peak from "../peak.webp";
import disco from "./disco.webp";
import jungle from "./jungle.webp";
import train from "./train.webp";
import whale from "./whale.webp";
import "./artwork.css";

const prints = [jungle, disco, whale, peak, train];

export function SessionArtwork({ sessionKey }: { sessionKey: string }) {
  // ISO calendar dates parse at UTC midnight, so daylight saving never skips a print.
  const day = Date.parse(sessionKey) / 86_400_000;
  return (
    <div className="session-artwork">
      <img alt="" src={prints[day % prints.length]} />
    </div>
  );
}
