"""Minimal custom GUI for pyX2Cscope, built with Tkinter.

A starting point for your own user interface: it only uses the public pyX2Cscope API and Tkinter,
which ships with Python, so it runs after a plain ``pip install pyx2cscope`` (no Qt, no extra).

- Pick a variable from the dropdown, which lists every variable of the ELF file, and press **Watch**
  to add it to the list. Typing in the dropdown narrows it to the names that contain the text.
  Values are refreshed every REFRESH_MS milliseconds.
- Select a row, type a value and press **Write** to change the variable on the target.
- **Remove** takes the selected variable off the list.

The ELF file and the COM port are read from config.ini (see pyx2cscope.utils). Run it with
``python minimal_gui.py``.
"""

import tkinter as tk
from tkinter import messagebox, ttk

from pyx2cscope.utils import get_com_port, get_elf_file_path
from pyx2cscope.x2cscope import X2CScope

REFRESH_MS = 250          # value refresh period
WINDOW_TITLE = "pyX2Cscope - minimal GUI"


class MinimalGui:
    """Watch and write firmware variables in a small Tkinter window."""

    def __init__(self, root: tk.Tk, x2cscope: X2CScope, elf_file: str = ""):
        """Build the window.

        Args:
            root: The Tkinter root window.
            x2cscope: A connected X2CScope instance.
            elf_file: The loaded ELF file, shown in the status line.
        """
        self.root = root
        self.x2cscope = x2cscope
        self.variables = {}  # name -> Variable
        self.all_names = x2cscope.list_variables()

        root.title(WINDOW_TITLE)
        frame = ttk.Frame(root, padding=8)
        frame.pack(fill=tk.BOTH, expand=True)

        # Row 1: variable dropdown and Watch button
        self.name_entry = ttk.Combobox(frame, width=45, values=self.all_names)
        self.name_entry.grid(row=0, column=0, sticky="ew")
        self.name_entry.bind("<KeyRelease>", self.filter_names)
        self.name_entry.bind("<Return>", lambda _event: self.add_variable())
        self.name_entry.bind("<<ComboboxSelected>>", lambda _event: self.add_variable())
        ttk.Button(frame, text="Watch", command=self.add_variable).grid(row=0, column=1, padx=4)
        ttk.Button(frame, text="Remove", command=self.remove_variable).grid(row=0, column=2)

        # Row 2: watch list
        self.table = ttk.Treeview(frame, columns=("value",), height=12)
        self.table.heading("#0", text="Variable")
        self.table.heading("value", text="Value")
        self.table.column("#0", width=320)
        self.table.column("value", width=140, anchor=tk.E)
        self.table.grid(row=1, column=0, columnspan=3, sticky="nsew", pady=6)

        # Row 3: write a value to the selected variable
        self.value_entry = ttk.Entry(frame, width=20)
        self.value_entry.grid(row=2, column=0, sticky="e")
        self.value_entry.bind("<Return>", lambda _event: self.write_value())
        ttk.Button(frame, text="Write", command=self.write_value).grid(row=2, column=1, padx=4)

        self.status = ttk.Label(frame, text=f"Connected, {len(self.all_names)} variables in {elf_file}",
                                foreground="gray")
        self.status.grid(row=3, column=0, columnspan=3, sticky="w")

        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        self.refresh()

    def filter_names(self, event):
        """Show only the variables that contain the typed text in the dropdown.

        Args:
            event: The Tkinter key event.
        """
        if event.keysym in ("Return", "Up", "Down", "Escape"):
            return
        text = self.name_entry.get().strip().lower()
        self.name_entry["values"] = [name for name in self.all_names if text in name.lower()]

    def add_variable(self):
        """Add the variable selected in the dropdown to the watch list."""
        name = self.name_entry.get().strip()
        if not name or name in self.variables:
            return
        variable = self.x2cscope.get_variable(name)
        if variable is None:
            self.status.config(text=f"'{name}' is not in the ELF file")
            return
        self.variables[name] = variable
        self.table.insert("", tk.END, iid=name, text=name, values=("",))
        self.name_entry.set("")
        self.name_entry["values"] = self.all_names
        self.status.config(text=f"Watching {len(self.variables)} variable(s)")

    def remove_variable(self):
        """Remove the selected variable from the watch list."""
        for name in self.table.selection():
            self.table.delete(name)
            self.variables.pop(name, None)

    def write_value(self):
        """Write the value field to the selected variable."""
        selection = self.table.selection()
        if not selection:
            self.status.config(text="Select a variable first")
            return
        name = selection[0]
        text = self.value_entry.get().strip()
        try:
            value = float(text) if "." in text else int(text, 0)  # 0x.. and 0b.. work too
            self.variables[name].set_value(value)
        except ValueError as error:  # bad number or outside the variable's range
            messagebox.showerror(WINDOW_TITLE, f"Cannot write '{text}' to {name}:\n{error}")
            return
        self.status.config(text=f"{name} = {value}")

    def refresh(self):
        """Read all watched variables and schedule the next refresh."""
        for name, variable in self.variables.items():
            value = variable.get_value()  # None on a communication error
            self.table.set(name, "value", "error" if value is None else value)
        self.root.after(REFRESH_MS, self.refresh)


def main():
    """Connect to the target and run the GUI until the window is closed."""
    elf_file = get_elf_file_path()
    x2cscope = X2CScope(port=get_com_port(), elf_file=elf_file)
    root = tk.Tk()
    try:
        MinimalGui(root, x2cscope, elf_file)
        root.mainloop()
    finally:
        x2cscope.disconnect()


if __name__ == "__main__":
    main()
