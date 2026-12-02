// Variable search dialog (Ctrl+K): any view asks for one or more variables with pickVariables().

export interface PickedVariable {
  name: string;
  sfr: boolean;
}

export const picker = $state({
  open: false,
  title: "Add variable",
  multiple: false,
  max: 0,
  resolve: null as ((picked: PickedVariable[]) => void) | null,
});

export function pickVariables(options: { title?: string; multiple?: boolean; max?: number } = {}): Promise<PickedVariable[]> {
  picker.resolve?.([]);
  return new Promise((resolve) => {
    picker.title = options.title ?? "Add variable";
    picker.multiple = options.multiple ?? false;
    picker.max = options.max ?? 0;
    picker.resolve = resolve;
    picker.open = true;
  });
}

export function closePicker(picked: PickedVariable[]) {
  const resolve = picker.resolve;
  picker.open = false;
  picker.resolve = null;
  resolve?.(picked);
}
