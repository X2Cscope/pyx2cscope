Graphical User Interface
========================

pyX2Cscope ships with one graphical interface, the **pyX2Cscope app** (see
:doc:`app`).  It connects to a target, reads and writes variables, records
scope and stream data, shows a dashboard and runs Python scripts.  The same
app runs in its own desktop window or is served to browsers.

.. image:: images/app_workspace.jpg
   :alt: The Workspace of the app: watch list, scope and script bar

Try it without hardware with ``pyx2cscope --demo`` (see :ref:`demo-dashboard`).

.. list-table::
   :widths: 20 40 40
   :header-rows: 1

   * -
     - Desktop window
     - Browser
   * - **Best for**
     - Desktop / laptop, single user
     - Remote access, shared setups, headless machines
   * - **How to start**
     - ``python -m pyx2cscope``
     - ``python -m pyx2cscope -w`` (port 5000, ``-wp`` to change)
   * - **Access**
     - Own window on the local machine
     - Any browser: ``http://<host>:5000/``, including phones and tablets
   * - **Files**
     - Native file dialogs, files of this computer
     - Built-in file browser of the folders the server shares (``--root``)
   * - **Standalone exe**
     - ``pyX2Cscope.exe`` (default)
     - ``pyX2Cscope.exe -w``

Other computers and phones sign in with a password.  Set it and switch on
**Allow access from other computers** in the **Settings** view, which also
shows a QR code per address; on headless systems use ``--set-password`` and
``-w --host 0.0.0.0`` (see :ref:`app-remote-access`).  Clients on the same
computer need no password.

The app is also an example of how to build your own GUI on top of the
pyX2Cscope API - the backend (``pyx2cscope/app``) has no web code and its REST
API is documented at ``/docs``.

See the following sections for details:

.. toctree::
   :maxdepth: 1

   cli
   app
   scripting_scripts
   vscode
