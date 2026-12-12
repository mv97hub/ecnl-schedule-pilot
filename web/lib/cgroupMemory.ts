import { readFileSync } from "node:fs";

const USAGE_PATH = "/sys/fs/cgroup/memory.current";
const LIMIT_PATH = "/sys/fs/cgroup/memory.max";

/** A cgroup byte counter. `max` and any non-integer are skipped. */
export function cgroupBytes(text: string): number | undefined {
  const trimmed = text.trim();
  if (!/^\d+$/.test(trimmed)) return undefined;
  const value = Number(trimmed);
  if (!Number.isSafeInteger(value)) return undefined;
  return value;
}

export function readCgroupFile(path: string): string | undefined {
  try {
    return readFileSync(path, "utf8");
  } catch {
    return undefined;
  }
}

export function cgroupUsageBytes(): number | undefined {
  const text = readCgroupFile(USAGE_PATH);
  if (text === undefined) return undefined;
  return cgroupBytes(text);
}

/** `memory.max` containing the word max means the container has no limit. */
export function cgroupLimitBytes(): number | undefined {
  const text = readCgroupFile(LIMIT_PATH);
  if (text === undefined) return undefined;
  if (text.trim() === "max") return undefined;
  return cgroupBytes(text);
}
