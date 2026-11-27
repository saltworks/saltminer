''' --[auto-generated, do not modify this block]--
*
* SaltMiner - The open source vulnerability and pen testing management platform
* Copyright (C) 2024-2026 Saltworks Security, LLC
*
* This program is free software: you can redistribute it and/or modify
* it under the terms of the GNU General Public License as published by
* the Free Software Foundation, either version 3 of the License.
*
* This program is distributed in the hope that it will be useful,
* but WITHOUT ANY WARRANTY; without even the implied warranty of
* MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
* GNU General Public License for more details.
*
* You should have received a copy of the GNU General Public License
* along with this program. If not, see <https://www.gnu.org/licenses/>.
*
* ----
'''

import json
import logging
import os
import datetime
import ntpath

from .EncryptionHelper import EncryptionHelper
from .ElasticClient import ElasticClient
from .ApplicationExceptions import ApplicationConfigurationException

_MISSING = object()  # sentinel: distinguishes "no default provided" from default=None

class ApplicationSettings(object):
    """Settings class - automatic handling of encryption/decryption for settings ending in 'Secret' or 'Password'"""

    def __init__(self, configFiles, sourceConfigFiles, keyFile = 'saltminer.key', autoEncryptCreds = True):
        self.EnableLogging = False
        self.__EncryptionTag = "e$Fernet$"
        self.__Flags = []
        self.__Config = {}
        self.__ConfigFiles = {}
        self.__Sources = {}
        self.__SourceConfigFiles = {}
        self.Load(configFiles, sourceConfigFiles)
        self.__EncryptSuffixes = self.Get("Main", "EncryptedPropertySuffixes", [ "password", "secret", "apikey", "token" ])
        cs_env = os.environ.get(ElasticClient.ELASTIC_CONNECT_STR_ENV, "")
        if cs_env:
            self.__Log("info", f"Found {ElasticClient.ELASTIC_CONNECT_STR_ENV} environment variable, overriding Elastic connection string")
            self.Set("Elastic", ElasticClient.ELASTIC_CONNECT_STR_CONFIG, cs_env, save=False)
        
        self.__Eh = EncryptionHelper(keyFile)
        self.Application = None
        if autoEncryptCreds:
            self.EncryptCredentials()
        self.__Log("debug", "Settings class initialization complete")

    @staticmethod
    def __PathLeaf(path):
        head, tail = ntpath.split(path)
        return tail or ntpath.basename(head)
        
    def __Log(self, sev, msg):
        # Can't log until Application configures it, so just print something if not yet enabled
        if not self.EnableLogging:
            print(f"{datetime.datetime.now():%Y-%m-%d %H:%M} [PRELOG] [{sev.upper()}] {msg}")
            return
        if sev.lower() == "info":
            logging.info(msg)
        elif sev.lower() == "warn":
            logging.warning(msg)
        elif sev.lower() == "error":
            logging.error(msg)
        elif sev.lower() == "critical":
            logging.critical(msg)
        else:
            logging.debug(msg)

    def __IsEncrypted(self, value):
        return str(value).startswith(self.__EncryptionTag)

    def __EncryptSetting(self, config, section, key, isSource, save=True):
        self.__Log("debug", f"Encrypting '{section}.{key}' setting")
        val = self.__GetFromConfig(config, section, key, None, isSource)
        if not val:
            raise ApplicationConfigurationException("Cannot encrypt empty / null value")
        val = self.__Eh.Encrypt(val)
        if isSource:
            self.SetSource(section, key, val, save)
        else:
            self.Set(section, key, val, save)

    def __ShouldBeEncrypted(self, key, value):
        if not value or not isinstance(value, str) or self.__IsEncrypted(value):
            return False
        return any(key.lower().endswith(k.lower()) for k in self.__EncryptSuffixes)

    def __MakeItDirty(self, section, isSource):
        if isSource:
            self.__SourceConfigFiles[section]['dirty'] = True
        else:
            self.__ConfigFiles[section]['dirty'] = True

    def __GetFromConfig(self, config, section, key, default, isSource):
        template = (f"source '{section}' and key '{key}'." if isSource else f"config '{section}' and key '{key}'.")
        if section not in config.keys() or key not in config[section].keys():
            if default is not _MISSING:
                return default
            msg = f"Settings incorrect or missing value for {template}"
            self.__Log("error", msg)
            raise ApplicationConfigurationException(msg)

        # Ok we have the value
        value = config[section][key]

        # Decrypt if needed
        try:
            if not value:
                return value
            if self.__IsEncrypted(value):
                self.__Log("debug", f"Decrypting {template}")
                return self.__Eh.Decrypt(value)
            return value
        except Exception as e:
            errMsg = f"Failed to decrypt encrypted {template}"
            self.__Log("error", errMsg)
            raise ApplicationConfigurationException(errMsg) from e

    def __SetToConfig(self, config, section, key, value, isSource=False, save=True):
        template = (f"source '{section}' and key '{key}'." if isSource else f"config '{section} and key '{key}'.")

        config[key] = value
        
        # if save == False then it's ephemeral and doesn't need to be saved to file, encrypted, etc.
        if not save:
            return
        
        self.__MakeItDirty(section, isSource)

        # Encrypt if needed
        try:
            if value and self.__ShouldBeEncrypted(key, value):
                self.__Log("debug", f"Encrypting {template}")
                config[key] = self.__Eh.Encrypt(value)
        except Exception as e:
            errMsg = f"Failed to encrypt {template}"
            self.__Log("error", errMsg)
            raise ApplicationConfigurationException(errMsg) from e

        try:
            self.Save()
        except Exception as e:
            errMsg = f"Failed to save {template}"
            self.__Log("error", errMsg)
            raise ApplicationConfigurationException(errMsg) from e

    def Load(self, configFiles, sourceConfigFiles):
        ''' Loads settings from disk '''
        self.__Log("debug", f"Loading settings - {len(configFiles)} config file(s) and {len(sourceConfigFiles)} source config file(s)")
        if not self.__Config:
            self.__Config = {}
        for cf in configFiles:
            fname = self.__PathLeaf(cf)[:-5]
            try:
                with open(cf) as jsonData:
                    self.__Config[fname] = json.loads(jsonData.read())
                    self.__ConfigFiles[fname] = { "file": cf, "dirty": False }
            except Exception as e:
                raise ApplicationConfigurationException(f"Failed to load config json file '{fname}'") from e
        if not self.__Sources:
            self.__Sources = {}
        for cf in sourceConfigFiles:
            fname = self.__PathLeaf(cf)[:-5]
            try:
                with open(cf) as jsonData:
                    data = json.loads(jsonData.read())
                    self.__Sources[data['SourceName']] = data
                    self.__SourceConfigFiles[data['SourceName']] = { "file": cf, "dirty": False }
            except Exception as e:
                raise ApplicationConfigurationException(f"Failed to load source config json file '{fname}'") from e
        if 'Flags' in self.__Config.keys():
            self.__Flags = self.__Config['Flags']['Flags']
        else:
            self.__Flags = []

    def Save(self):
        ''' Writes settings to disk for files that have changed '''
        self.__Log("debug", "Saving settings")
        for cf in self.__ConfigFiles.keys():
            key = self.__ConfigFiles[cf]
            if key['dirty']:
                self.__Log("debug", f"Saving config '{cf}' to file '{key['file']}'")
                with open(key['file'], "w") as file:
                    json.dump(self.__Config[cf], file, indent=2)
                key['dirty'] = False
        for cf in self.__SourceConfigFiles.keys():
            key = self.__SourceConfigFiles[cf]
            if key['dirty']:
                self.__Log("debug", f"Saving source config '{cf}' to file '{key['file']}'")
                with open(key['file'], "w") as file:
                    json.dump(self.__Sources[cf], file, indent=2)
                key['dirty'] = False

    def FlagSet(self, key):
        ''' Returns True if requested flag is present in settings, False if not '''
        return key in self.__Flags

    def Clear(self, section, key, isSource=False, save=True):
        ''' Clears a setting, optionally saving the update to disk '''
        if isSource:
            self.SetSource(section, key, "", save)
        else:
            self.SetConfig(section, key, "", save)

    def GetSourceDict(self, sourceName):
        ''' Returns an entire source config as a Dict '''
        if sourceName not in self.__Sources.keys():
            msg = f"Source '{sourceName}' not found in configuration."
            self.__Log("error", msg)
            raise ApplicationConfigurationException(msg)
        return self.__Sources[sourceName]

    def GetSource(self, sourceName, key, default=_MISSING):
        ''' Gets a source config setting value by passed source name and key, returning an optional default value if setting is not found and automatically decrypting if needed '''
        return self.__GetFromConfig(self.__Sources, sourceName, key, default, True)

    def GetSourceKeyList(self, sourceName, key="ApiKeys"):
        '''
        Returns the list setting `key` of a source as copies, with the ClientSecret of each entry
        decrypted.  Returns [] when the key is absent.  The in-memory config keeps the ciphertext,
        so a later Save() never writes a plain-text secret.
        '''
        source = self.GetSourceDict(sourceName)
        entries = source.get(key)
        if not entries:
            return []
        if not isinstance(entries, list):
            msg = f"Source '{sourceName}' setting '{key}' must be a list."
            self.__Log("error", msg)
            raise ApplicationConfigurationException(msg)
        result = []
        for i, entry in enumerate(entries):
            if not isinstance(entry, dict):
                result.append(entry)  # the caller names the bad entry; nothing here to decrypt
                continue
            copy = dict(entry)
            secret = copy.get("ClientSecret")
            if secret and self.__IsEncrypted(secret):
                try:
                    copy["ClientSecret"] = self.__Eh.Decrypt(secret)
                except Exception as e:
                    msg = f"Failed to decrypt {key} entry {i} (ClientId '{copy.get('ClientId')}') for source '{sourceName}'"
                    self.__Log("error", msg)
                    raise ApplicationConfigurationException(msg) from e
            result.append(copy)
        return result

    def GetSourceNames(self):
        ''' Gets a list of source config names '''
        return self.__Sources.keys()

    def GetDict(self, section):
        ''' Gets an entire config file as a Dict '''
        if section not in self.__Config.keys():
            msg = f"Configuration section '{section}' not found - check to make sure '{section}.json' exists."
            self.__Log("error", msg)
            raise ApplicationConfigurationException(msg)
        return self.__Config[section]

    def Get(self, section, key, default=_MISSING):
        ''' Gets a setting value by passed section and key, returning an optional default value if setting is not found and automatically decrypting if needed '''
        return self.__GetFromConfig(self.__Config, section, key, default, False)
    
    def GetConfigNames(self):
        ''' Gets a list of config names '''
        return self.__Config.keys()

    def Set(self, section, key, value, save=True):
        ''' Sets a config setting, optionally saving it '''
        config = self.GetDict(section)
        self.__SetToConfig(config, section, key, value, False, save)

    def SetSource(self, sourceName, key, value, save=True):
        ''' Sets a source config setting, optionally saving it '''
        config = self.GetSourceDict(sourceName)
        self.__SetToConfig(config, sourceName, key, value, True, save)

    def EncryptCredentials(self):
        ''' Searches all settings for those ending in "Password" or "Secret" and encrypts them if not already encrypted, saving the updates to the settings file on disk.'''
        didit = False
        self.__Log("debug", "Encrypting credential settings")
        for section in self.__Config.keys():
            for key in self.__Config[section].keys():
                if self.__ShouldBeEncrypted(key, self.__Config[section][key]):
                    self.__EncryptSetting(self.__Config, section, key, False)
                    didit = True
        for source in self.__Sources.keys():
            for key in self.__Sources[source].keys():
                if self.__ShouldBeEncrypted(key, self.__Sources[source][key]):
                    self.__EncryptSetting(self.__Sources, source, key, True)
                    didit = True
        # FOD API key pool: the secrets inside the ApiKeys list are encrypted here because the
        # suffix check above only sees top-level string settings.
        for source in self.__Sources.keys():
            keys = self.__Sources[source].get("ApiKeys")
            if self.__Sources[source].get("Source") != "FOD" or not isinstance(keys, list):
                continue
            for entry in keys:
                secret = entry.get("ClientSecret") if isinstance(entry, dict) else None
                if secret and isinstance(secret, str) and not self.__IsEncrypted(secret):
                    self.__Log("debug", f"Encrypting 'ApiKeys' ClientSecret for source '{source}'")
                    entry["ClientSecret"] = self.__Eh.Encrypt(secret)
                    self.__MakeItDirty(source, True)
                    didit = True
        if didit:
            self.Save()
