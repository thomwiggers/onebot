========
Usage
========

Use the ``onebot`` command to run stuff.

--------------
Configuration
--------------

You can use this sample configuration file:

.. literalinclude:: config.ini

Most options should mostly speak for themselves.
Note that the plugin settings are (obviously) plugin-dependant.
You should consult the manual for each plugin to figure out what you need to set.

This project is based on *irc3*.
irc3 plugins are compatible with OneBot.
Some OneBot plugins make use of irc3 modules.
See the module :mod:`onebot.plugin`.
You should consult the `irc3 documentation`__ for information about irc3 plugins.

__ irc3_

Secrets in environment variables
================================

Any setting can also come from an environment variable, so that passwords and API
keys don't need to be in the configuration file.
Name the variable ``IRC3__<SECTION>__<KEY>``, in upper case, and write each dot in
the section name as two underscores. For example:

.. code-block:: bash

    # [bot] password and sasl_password
    IRC3__BOT__PASSWORD=...
    IRC3__BOT__SASL_PASSWORD=...
    # [onebot.plugins.urlinfo] youtube_api_key
    IRC3__ONEBOT__PLUGINS__URLINFO__YOUTUBE_API_KEY=...
    # [onebot.plugins.urlinfo.mediawiki_sites.wiki.example.com] password
    IRC3__ONEBOT__PLUGINS__URLINFO__MEDIAWIKI_SITES__WIKI__EXAMPLE__COM__PASSWORD=...

The environment variable wins if the setting is also in the configuration file.

* The section must exist in the configuration file, even if it is empty.
  Otherwise irc3 silently ignores the variable.
* Write MediaWiki section names without quotes to set them from the environment.
* Values are converted like those in the file: one of only digits becomes a number,
  and loses its leading zeros.
* Lists, such as ``commands`` of ``onebot.plugins.execute``, have one item per line.
  Start the value with a newline if there is only one item, such as a NickServ
  ``IDENTIFY`` command.

.. autofunction:: onebot.run
    :noindex:

.. _irc3: http://irc3.readthedocs.io/
