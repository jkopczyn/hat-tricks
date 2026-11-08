import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { FileStore } from "./file";

let dir: string;
let file: string;

beforeEach(async () => {
  dir = await mkdtemp(path.join(tmpdir(), "hat-tricks-"));
  file = path.join(dir, "nested", "data.json");
});
afterEach(() => rm(dir, { recursive: true, force: true }));

const people = [
  { id: "p1", name: "Ada", email: "ada@example.com" },
  { id: "p2", name: "  ", email: null },
];

async function seed(extra: Partial<Record<string, unknown>> = {}) {
  await writeFile(
    path.join(dir, "data.json"),
    JSON.stringify({ people, steals: [], schedule: null, ...extra }),
  );
  return new FileStore({ file: path.join(dir, "data.json") });
}

describe("FileStore", () => {
  it("is empty when the file does not exist yet", async () => {
    const store = new FileStore({ file });
    expect(await store.loadSteals()).toEqual({ steals: [], names: new Map() });
    expect(await store.listStealLog()).toEqual([]);
    expect(await store.loadSchedule()).toEqual({ raw: undefined, version: 0 });
    expect(await store.findPeople("a")).toEqual([]);
  });

  it("creates the file and its directory on the first write", async () => {
    const store = new FileStore({ file });
    await store.saveSchedule("[]", 0, "admin");
    expect(JSON.parse(await readFile(file, "utf8")).schedule.version).toBe(1);
  });

  it("records, lists and deletes steals", async () => {
    const store = await seed();
    const at = new Date("2020-01-03T22:00:00Z");
    await store.recordSteal({ hatId: "wizard", userId: "p1", stolenAt: at }, "admin");
    await store.recordSteal(
      { hatId: "crown", userId: "p2", stolenAt: new Date("2020-01-03T21:00:00Z") },
      "admin",
    );

    const { steals, names } = await store.loadSteals();
    expect(steals.map((s) => s.hatId)).toEqual(["crown", "wizard"]);
    expect(steals[1]).toEqual({ hatId: "wizard", userId: "p1", stolenAt: at });
    expect(names.get("p1")).toBe("Ada");
    expect(names.get("p2")).toBe("Someone");

    const log = await store.listStealLog();
    expect(log.map((r) => r.hatId)).toEqual(["wizard", "crown"]);
    expect(log[0]).toMatchObject({ thief: "Ada", recordedBy: "admin" });

    await store.deleteSteal(log[0].id);
    expect((await store.listStealLog()).map((r) => r.id)).toEqual([log[1].id]);
  });

  it("keeps concurrent writes", async () => {
    const store = await seed();
    const at = new Date("2020-01-03T22:00:00Z");
    await Promise.all(
      ["wizard", "crown", "fuzzy"].map((hatId) =>
        store.recordSteal({ hatId: hatId as "wizard", userId: "p1", stolenAt: at }, "a"),
      ),
    );
    expect((await store.listStealLog()).length).toBe(3);
  });

  it("searches people by name or email, case-insensitively", async () => {
    const store = await seed();
    expect((await store.findPeople("ADA")).map((p) => p.id)).toEqual(["p1"]);
    expect((await store.findPeople("example.com")).map((p) => p.id)).toEqual(["p1"]);
    expect(await store.findPeople("zz")).toEqual([]);
    expect(await store.findPeople("  ")).toEqual([]);
  });

  it("names eligible thieves and refuses unknown ids", async () => {
    const store = await seed();
    expect(await store.eligibleThiefName("p1")).toBe("Ada");
    expect(await store.eligibleThiefName("nobody")).toBeNull();
  });

  it("saves the schedule with a version check", async () => {
    const store = await seed();
    expect(await store.saveSchedule("[]", 0, "admin")).toBe(true);
    expect(await store.loadSchedule()).toEqual({ raw: "[]", version: 1 });
    expect(await store.saveSchedule("[1]", 0, "admin")).toBe(false);
    expect(await store.loadSchedule()).toEqual({ raw: "[]", version: 1 });
    expect(await store.saveSchedule("[1]", 1, "admin")).toBe(true);
    expect((await store.loadSchedule()).version).toBe(2);
  });

  it("uses the override schedule and refuses to replace it", async () => {
    const store = new FileStore({ file, scheduleOverride: "[]" });
    expect(await store.loadSchedule()).toEqual({ raw: "[]", version: 0 });
    expect(await store.saveSchedule("[1]", 0, "admin")).toBe(false);
  });
});
