import "server-only";

import { randomUUID } from "node:crypto";
import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import path from "node:path";
import { isHatId } from "../hats";
import type { Steal } from "../score";
import {
  publicName,
  type HatStore,
  type Person,
  type StealLogRow,
  type StoredSchedule,
} from "./types";

/**
 * The on-disk shape. People are listed by hand; steals and the schedule are
 * written by the admin tool. The file is rewritten whole on every change, so
 * it suits one server process, not several.
 */
export type FileData = {
  people: Person[];
  steals: {
    id: string;
    hatId: string;
    personId: string;
    stolenAt: string;
    recordedBy: string | null;
    createdAt: string;
  }[];
  schedule: {
    shifts: string;
    version: number;
    updatedBy: string;
    updatedAt: string;
  } | null;
};

const EMPTY: FileData = { people: [], steals: [], schedule: null };

export type FileStoreOptions = {
  /** Path of the JSON data file. Created on first write. */
  file: string;
  /**
   * A schedule given from outside the file, for example an environment
   * variable in a private deployment. When set it is what the game runs on and
   * the editor can't replace it.
   */
  scheduleOverride?: string;
};

export class FileStore implements HatStore {
  private queue: Promise<unknown> = Promise.resolve();

  constructor(private readonly options: FileStoreOptions) {}

  private async read(): Promise<FileData> {
    let text: string;
    try {
      text = await readFile(this.options.file, "utf8");
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return EMPTY;
      throw error;
    }
    const parsed = JSON.parse(text) as Partial<FileData>;
    return {
      people: parsed.people ?? [],
      steals: parsed.steals ?? [],
      schedule: parsed.schedule ?? null,
    };
  }

  private async write(data: FileData): Promise<void> {
    await mkdir(path.dirname(this.options.file), { recursive: true });
    const tmp = `${this.options.file}.${process.pid}.tmp`;
    await writeFile(tmp, JSON.stringify(data, null, 2) + "\n");
    await rename(tmp, this.options.file);
  }

  /** Read-modify-write, one at a time, so two actions can't drop each other's change. */
  private update<T>(fn: (data: FileData) => T | Promise<T>): Promise<T> {
    const run = this.queue.then(async () => {
      const data = await this.read();
      const result = await fn(data);
      await this.write(data);
      return result;
    });
    this.queue = run.catch(() => undefined);
    return run;
  }

  private personName(data: FileData, id: string): string | null {
    const person = data.people.find((p) => p.id === id);
    return person ? person.name : null;
  }

  async loadSteals() {
    const data = await this.read();
    const steals: Steal[] = [];
    const names = new Map<string, string>();
    const rows = [...data.steals].sort(
      (a, b) =>
        Date.parse(a.stolenAt) - Date.parse(b.stolenAt) ||
        Date.parse(a.createdAt) - Date.parse(b.createdAt) ||
        a.id.localeCompare(b.id),
    );
    for (const row of rows) {
      if (!isHatId(row.hatId)) continue;
      steals.push({
        hatId: row.hatId,
        userId: row.personId,
        stolenAt: new Date(row.stolenAt),
      });
      names.set(row.personId, publicName(this.personName(data, row.personId)));
    }
    return { steals, names };
  }

  async listStealLog(): Promise<StealLogRow[]> {
    const data = await this.read();
    return [...data.steals]
      .sort(
        (a, b) =>
          Date.parse(b.stolenAt) - Date.parse(a.stolenAt) ||
          Date.parse(b.createdAt) - Date.parse(a.createdAt),
      )
      .flatMap((row) =>
        isHatId(row.hatId)
          ? [
              {
                id: row.id,
                hatId: row.hatId,
                thief: this.personName(data, row.personId) ?? "Unknown",
                stolenAt: new Date(row.stolenAt),
                recordedBy: row.recordedBy,
              },
            ]
          : [],
      );
  }

  async findPeople(query: string): Promise<Person[]> {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    const data = await this.read();
    return data.people
      .filter(
        (p) =>
          p.name.toLowerCase().includes(q) ||
          (p.email?.toLowerCase().includes(q) ?? false),
      )
      .sort((a, b) => a.name.localeCompare(b.name))
      .slice(0, 20);
  }

  async eligibleThiefName(personId: string): Promise<string | null> {
    const data = await this.read();
    return this.personName(data, personId);
  }

  async recordSteal(steal: Steal, recordedBy: string): Promise<void> {
    await this.update((data) => {
      data.steals.push({
        id: randomUUID(),
        hatId: steal.hatId,
        personId: steal.userId,
        stolenAt: steal.stolenAt.toISOString(),
        recordedBy,
        createdAt: new Date().toISOString(),
      });
    });
  }

  async deleteSteal(id: string): Promise<void> {
    await this.update((data) => {
      data.steals = data.steals.filter((s) => s.id !== id);
    });
  }

  async loadSchedule(): Promise<StoredSchedule> {
    if (this.options.scheduleOverride !== undefined) {
      return { raw: this.options.scheduleOverride, version: 0 };
    }
    const data = await this.read();
    return data.schedule
      ? { raw: data.schedule.shifts, version: data.schedule.version }
      : { raw: undefined, version: 0 };
  }

  async saveSchedule(
    json: string,
    expectedVersion: number,
    updatedBy: string,
  ): Promise<boolean> {
    if (this.options.scheduleOverride !== undefined) return false;
    return this.update((data) => {
      const current = data.schedule?.version ?? 0;
      if (current !== expectedVersion) return false;
      data.schedule = {
        shifts: json,
        version: current + 1,
        updatedBy,
        updatedAt: new Date().toISOString(),
      };
      return true;
    });
  }
}
