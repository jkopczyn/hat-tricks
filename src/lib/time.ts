// Event-local time helpers. Everything the game shows is in Pacific time.

export const PACIFIC = "America/Los_Angeles";

const wallFormat = new Intl.DateTimeFormat("en-US", {
  timeZone: PACIFIC,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

type Wall = {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
};

function pacificParts(date: Date): Wall {
  const o: Record<string, number> = {};
  for (const p of wallFormat.formatToParts(date)) {
    if (p.type !== "literal") o[p.type] = Number(p.value);
  }
  // Some ICU builds print midnight as 24.
  return {
    year: o.year,
    month: o.month,
    day: o.day,
    hour: o.hour % 24,
    minute: o.minute,
  };
}

const pad = (n: number) => String(n).padStart(2, "0");

/** The datetime-local value ("2026-11-06T14:00") for an instant, in Pacific. */
export function toPacificWall(iso: string): string {
  const p = pacificParts(new Date(iso));
  return `${p.year}-${pad(p.month)}-${pad(p.day)}T${pad(p.hour)}:${pad(p.minute)}`;
}

/**
 * The instant a Pacific wall-clock time names, or null if malformed. Two
 * correction passes so a time near a DST switch lands on the right offset.
 */
export function fromPacificWall(wall: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(wall.trim());
  if (!m) return null;
  const [year, month, day, hour, minute] = m.slice(1).map(Number);
  const target = Date.UTC(year, month - 1, day, hour, minute);
  let guess = target;
  for (let i = 0; i < 2; i++) {
    const p = pacificParts(new Date(guess));
    const shown = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute);
    guess += target - shown;
  }
  const date = new Date(guess);
  return Number.isNaN(date.getTime()) ? null : date;
}
