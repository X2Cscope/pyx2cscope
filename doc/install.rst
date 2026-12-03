Installation
============

Create a virtual environment and install pyx2cscope using the following commands (Windows):

pyX2Cscope currently supports Python ``3.10`` to ``3.15``.

.. code-block:: python

   python -m venv .venv
   .venv\Scripts\activate
   pip install "pyx2cscope[app]"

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

Extras can be combined, e.g. ``pip install "pyx2cscope[app,examples]"`` (used by the Raspberry Pi
installer). Starting the app without its extra stops with the hint ``pip install "pyx2cscope[app]"``.
The quotes keep shells such as zsh from interpreting the brackets.

The standalone executable always contains the app and matplotlib.
Other packages a script needs, such as ``pandas`` or ``scipy``, are added with ``pyX2Cscope.exe --install``
(see :doc:`cli`).

Access to the app from other computers or phones needs a password, set in the **Settings** view of the
app (which also shows QR codes of the addresses) or with ``pyx2cscope --set-password``, see
:ref:`app-remote-access`.

System installation
-------------------

It is highly recommended to install python libraries underneath a virtual environment.

Nevertheless, to install at system level, we advise to install it on user area. (Global installation may not work.)
Execute the following lines:

.. code-block:: python
   
   pip install --user pyx2cscope

.. code-block:: python

   pip install --upgrade pyx2cscope

In case of unexpected issues executing pyx2cscope try to reinstall manually:

.. code-block:: python
   
   pip uninstall pyx2cscope
   pip cache purge
   pip install --user pyx2cscope 


After install you may check the current pyx2cscope version, in a terminal, run the following command:

.. code-block:: python

   pyx2cscope --version

For help or additional command line options, type:

.. code-block:: bash

   pyx2cscope --help

The log level used by pyX2Cscope is ERROR by default, possible values are
DEBUG, INFO, WARNING, ERROR, and  CRITICAL. To set a different log level start
pyX2Cscope with argument **-l** or **--log-level**

.. code-block:: bash

   pyx2cscope --log-level DEBUG
