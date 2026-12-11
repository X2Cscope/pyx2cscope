// Short labels of variable names for the plot legend: the last part of the name, with as many parts
// before it as needed to tell the names apart ("motor.idq.q", "motor.vdq.q" -> "idq.q", "vdq.q").

function parts(name: string): string[] {
  // split at "." and before "[", keep the brackets with their part: "a.b[1].c" -> ["a", "b[1]", "c"]
  return name.split(".").filter((p) => p !== "");
}

export function shortNames(names: string[]): string[] {
  const split = names.map(parts);
  const depth = names.map(() => 1);
  const label = (i: number) => split[i].slice(-depth[i]).join(".") || names[i];
  for (let guard = 0; guard < 16; guard++) {
    const labels = names.map((_, i) => label(i));
    const counts = new Map<string, number>();
    for (const l of labels) counts.set(l, (counts.get(l) ?? 0) + 1);
    let changed = false;
    labels.forEach((l, i) => {
      if ((counts.get(l) ?? 0) > 1 && depth[i] < split[i].length) {
        depth[i]++;
        changed = true;
      }
    });
    if (!changed) break;
  }
  return names.map((_, i) => label(i));
}
