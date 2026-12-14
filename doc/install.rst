Installation
============

pyX2Cscope supports Python ``3.10`` to ``3.15``. Create a virtual environment and install pyX2Cscope
with the app (Windows; for Linux and the Raspberry Pi see below):

.. code-block:: console

   python -m venv .venv
   .venv\Scripts\activate
   pip install "pyx2cscope[app]"
   pyx2cscope --demo                    # try the app on a simulated target

Without Python, use the standalone Windows executable (see below).

Optional features
-----------------

``pip install pyx2cscope`` installs only the library: the ``X2CScope`` class, the ELF parser and the
serial, CAN and TCP/IP interfaces. That is all you need for scripts, automated tests and your own user
interfaces. The app and plotting packages are optional extras:

.. list-table::
   :header-rows: 1

   * - Install
     - Adds
   * - ``pip install pyx2cscope``
     - Library only
   * - ``pip install "pyx2cscope[app]"``
     - The pyX2Cscope app, desktop window and browser (FastAPI, uvicorn, numpy, pywebview), see :doc:`app`
   * - ``pip install "pyx2cscope[examples]"``
     - numpy, matplotlib and pandas: everything the scripts in ``pyx2cscope/examples`` need, and
       plotting in your own scripts

Extras can be combined, e.g. ``pip install "pyx2cscope[app,examples]"``. Starting the app without its
extra stops with the hint ``pip install "pyx2cscope[app]"``. The quotes keep shells such as zsh from
interpreting the brackets.

Access to the app from other computers or phones needs a password, set in the **Settings** view of the
app (which also shows QR codes of the addresses) or with ``pyx2cscope --set-password``, see
:ref:`app-remote-access`.

Standalone executable (Windows)
-------------------------------

Every release on GitHub has a Windows executable, ``pyX2Cscope_win_amd64_<version>.zip``: unpack it and
start ``pyX2Cscope.exe``. It needs no Python and contains the app; other computers and phones connect
when **Allow access from other computers** is on in the **Settings** view. ``pyX2Cscope.exe -w`` serves
the app to browsers without a window (see :doc:`cli`). Packages for scripts, such as ``matplotlib``, ``pandas`` or ``scipy``, are added with
``pyX2Cscope.exe --install``; matplotlib needs its dependencies too:
``pyX2Cscope.exe --install matplotlib --with-deps`` (see :ref:`installing-extra-libraries`). The app
offers updates of the executable itself.

At the first start Windows may ask:

- **"Windows protected your PC"** (SmartScreen): the executable is not signed. Choose **More info**, then
  **Run anyway**.
- **Windows Firewall** asks whether pyX2Cscope may use the network only when **Allow access from other
  computers** is on (Settings view). Allow it for private networks if phones or other computers should
  connect; the window on this computer works without it.

If the window cannot open, pyX2Cscope says why and opens the app in the default browser instead.

Linux and other systems use pip; there is no executable for them.

Linux
-----

.. code-block:: bash

   python3 -m venv ~/.venvs/pyx2cscope
   ~/.venvs/pyx2cscope/bin/pip install "pyx2cscope[app]"
   ~/.venvs/pyx2cscope/bin/pyx2cscope -w          # the app in the browser: http://localhost:5000

Serial ports need the ``dialout`` group (``sudo usermod -a -G dialout $USER``, then log out and in).

``pyx2cscope -w`` works everywhere. The desktop window (``pyx2cscope`` without ``-w``) needs a web view
for pywebview; the simplest is Qt from pip:

.. code-block:: bash

   ~/.venvs/pyx2cscope/bin/pip install "pywebview[qt]"

Alternatively use GTK from the system packages (Debian/Ubuntu: ``sudo apt install python3-gi
gir1.2-webkit2-4.1``) in a venv created with ``python3 -m venv --system-site-packages``. Updates are
offered by the app and installed with pip into the same environment.

.. _raspberry-pi:

Raspberry Pi
------------

A Raspberry Pi next to the board can run pyX2Cscope as a service: the screen of the Pi shows a dashboard
in a kiosk browser, other computers and phones open the app in their browser. This was written for
Raspberry Pi OS Bookworm (Debian 12) and Trixie (Debian 13) on a Raspberry Pi 4 or 5; the commands are
the same unless a step says otherwise.

1. **Install pyX2Cscope** in a venv (the ``examples`` extra adds plotting for scripts):

   .. code-block:: bash

      python3 -m venv ~/.local/share/pyx2cscope/venv
      ~/.local/share/pyx2cscope/venv/bin/pip install "pyx2cscope[app,examples]"
      sudo usermod -a -G dialout $USER            # serial ports of the debugger; log out and in

2. **Set the password** other computers sign in with (the Pi itself needs none):

   .. code-block:: bash

      ~/.local/share/pyx2cscope/venv/bin/pyx2cscope --set-password

3. **Make the dashboard** the Pi shows. Copy the firmware's ELF file to the Pi, e.g.
   ``~/bench/firmware.elf``. Start ``~/.local/share/pyx2cscope/venv/bin/pyx2cscope -w`` once, open
   ``http://<pi>:5000`` from your computer (or ``http://localhost:5000`` on the Pi), connect with the ELF
   file and the serial port (``AUTO`` finds the debugger), build the dashboard and **Save** it, e.g. as
   ``~/bench/motor.x2cd.json``. The dashboard file stores the connection, so the service needs no other
   options. Try it with ``pyx2cscope --demo -w`` first if no board is at hand. Stop it with Ctrl+C.

4. **Start it as a service** at boot. Create ``/etc/systemd/system/pyx2cscope.service`` (replace ``pi``
   with your user name; quote paths with spaces):

   .. code-block:: ini

      [Unit]
      Description=pyX2Cscope
      After=network-online.target
      Wants=network-online.target

      [Service]
      User=pi
      WorkingDirectory=/home/pi/bench
      ExecStart=/home/pi/.local/share/pyx2cscope/venv/bin/pyx2cscope -w --host 0.0.0.0 --dashboard "/home/pi/bench/motor.x2cd.json"
      Restart=on-failure
      RestartSec=5

      [Install]
      WantedBy=multi-user.target

   .. code-block:: bash

      sudo systemctl daemon-reload
      sudo systemctl enable --now pyx2cscope
      journalctl -u pyx2cscope -f                 # the log; Ctrl+C ends it

   ``--host 0.0.0.0`` accepts other computers (with the password). If the debugger is not plugged in at
   boot, the service still runs and the dashboard shows a **Connect** button.

5. **Kiosk: the dashboard on the screen of the Pi.** Both releases use the Wayland desktop labwc. Install
   Chromium (Bookworm: ``sudo apt install chromium-browser``, Trixie: ``sudo apt install chromium``)
   and add one line to ``~/.config/labwc/autostart`` (create the file if needed; on Bookworm the command is
   ``chromium-browser``):

   .. code-block:: bash

      chromium --kiosk --noerrdialogs --disable-infobars --password-store=basic http://localhost:5000/dashboard &

   Reboot. The browser on the Pi needs no password; Alt+F4 closes it. Older Bookworm images still use the
   Wayfire desktop: switch to labwc in ``sudo raspi-config`` (Advanced Options, Wayland), or put the
   command in the ``[autostart]`` section of ``~/.config/wayfire.ini`` as ``kiosk = chromium ...``.

**Change the dashboard:** edit it in the browser and **Save**; it is the file of the service. To show
another file, change ``--dashboard`` in the service file, then ``sudo systemctl daemon-reload`` and
``sudo systemctl restart pyx2cscope``.

**Update:** ``~/.local/share/pyx2cscope/venv/bin/pip install --upgrade "pyx2cscope[app,examples]"``,
then ``sudo systemctl restart pyx2cscope`` (or accept the update the app offers, then restart the
service).

**Remove:** ``sudo systemctl disable --now pyx2cscope``, delete the service file, the line in the labwc
autostart and ``~/.local/share/pyx2cscope``.

Without a virtual environment
-----------------------------

A virtual environment is recommended. Without one, install into the user area (a global installation
may need administrator rights and can conflict with system packages):

.. code-block:: console

   pip install --user "pyx2cscope[app]"
   pip install --user --upgrade "pyx2cscope[app]"     # update

If pyX2Cscope behaves unexpectedly after an update, reinstall it:

.. code-block:: console

   pip uninstall pyx2cscope
   pip cache purge
   pip install --user "pyx2cscope[app]"

Check the installation
----------------------

.. code-block:: console

   pyx2cscope --version
   pyx2cscope --help
   pyx2cscope --log-level DEBUG       # more log output: DEBUG, INFO, WARNING, ERROR (default), CRITICAL

All options are described in :doc:`cli`.
