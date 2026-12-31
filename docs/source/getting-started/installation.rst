################
Installation
################

This repository currently uses a source-based setup flow for development and
contributor onboarding.

Supported Python versions are **3.11 and 3.12**. Python **3.12** is the
recommended version, and the uv installer uses it automatically.

Recommended setup
=================

Mac / Linux
-------------

.. code-block:: bash

   ./scripts/setup.sh
   ./scripts/start.sh

Windows
-------

.. code-block:: bat

   scripts\setup.bat
   scripts\start.bat

.. note::

   The setup scripts create the virtual environment, install Python
   dependencies, install the solvers that are missing (GLPK and CBC), and
   download demo data. On macOS and Linux the solvers come from conda-forge and
   go in ``~/.local/opt/muiogo-solvers``. They need no Homebrew, no conda and no
   password. Solvers that are already on the computer stay in use. Running the
   setup again repairs what is missing.

Manual dependency installation
==============================

For advanced users, you can install Python dependencies manually with
``pip install -r requirements.txt``, but that path still requires a supported
Python version (3.11 or 3.12) and does not add compatibility for newer Python
releases.
