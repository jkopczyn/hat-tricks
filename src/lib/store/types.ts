// What the app needs from wherever steals, people and the schedule are kept.
// Two backends implement it: a JSON file (no database) and Postgres.

import type { HatId } from "../hats";
import type { Steal } from "../score";

/** Someone who can be named as a thief. Email is optional and only shown to admins. */
export type Person = { id: string; name: string; email: string | null };

export type StealLogRow = {
  id: string;
  hatId: HatId;
  thief: string;
  stolenAt: Date;
  recordedBy: string | null;
};

export type StoredSchedule = { raw: string | undefined; version: number };

export interface HatStore {
  /** Every recorded theft, oldest first, with the thieves' public names. */
  loadSteals(): Promise<{ steals: Steal[]; names: Map<string, string> }>;
  /** Every recorded theft, newest first, for the admin tool. */
  listStealLog(): Promise<StealLogRow[]>;
  /** People whose name or email contains the query, for the admin tool. */
  findPeople(query: string): Promise<Person[]>;
  /** The person's display name, or null if they can't be recorded as a thief. */
  eligibleThiefName(personId: string): Promise<string | null>;
  recordSteal(steal: Steal, recordedBy: string): Promise<void>;
  deleteSteal(id: string): Promise<void>;
  /** The stored schedule JSON, with version 0 when none has been saved. */
  loadSchedule(): Promise<StoredSchedule>;
  /** False, and nothing written, if the schedule has moved past expectedVersion. */
  saveSchedule(
    json: string,
    expectedVersion: number,
    updatedBy: string,
  ): Promise<boolean>;
}

export const PEOPLE_MIN_CHARS = 2;
export const PEOPLE_QUERY_MAX = 100;

/** A thief's public name: the stored name, or a placeholder when blank. */
export function publicName(name: string | null | undefined): string {
  const trimmed = name?.trim();
  return trimmed ? trimmed : "Someone";
}
