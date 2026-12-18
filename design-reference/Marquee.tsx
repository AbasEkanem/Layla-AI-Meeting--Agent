// Two identical tracks, each translating by -100%, give a seamless loop.
export default function Marquee({ children }: { children: React.ReactNode }) {
  const track = "flex min-w-full shrink-0 items-center justify-around gap-14 pr-14 animate-marquee motion-reduce:animate-none group-hover:[animation-play-state:paused]";
  return (
    <div className="group flex w-full overflow-hidden [mask-image:linear-gradient(to_right,transparent,#000_14%,#000_86%,transparent)]">
      <div className={track}>{children}</div>
      <div className={track} aria-hidden="true">{children}</div>
    </div>
  );
}
