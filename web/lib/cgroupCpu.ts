import { readFileSync } from "node:fs";

const CPU_STAT_PATH = "/sys/fs/cgroup/cpu.stat";

/** Cumulative CPU seconds from a cgroup v2 cpu.stat body. Missing usage_usec is skipped. */
export function cgroupCpuSeconds(text: string): number | undefined {
  for (const line of text.split("\n")) {
    const parts = line.trim().split(/\s+/);
    if (parts[0] !== "usage_usec") continue;
    if (parts.length < 2 || !/^\d+$/.test(parts[1])) return undefined;
    const usec = Number(parts[1]);
    if (!Number.isSafeInteger(usec)) return undefined;
    return usec / 1_000_000;
  }
  return undefined;
}

/** Cumulative CPU seconds. A missing or unreadable cpu.stat is skipped. */
export function cgroupCpuUsageSeconds(path: string = CPU_STAT_PATH): number | undefined {
  try {
    return cgroupCpuSeconds(readFileSync(path, "utf8"));
  } catch {
    return undefined;
  }
}
