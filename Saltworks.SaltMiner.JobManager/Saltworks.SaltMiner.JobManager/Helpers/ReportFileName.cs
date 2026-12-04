/* --[auto-generated, do not modify this block]--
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
*/

﻿using Microsoft.Extensions.Logging;
using Saltworks.SaltMiner.UiApiClient;
using Saltworks.SaltMiner.UiApiClient.ViewModels;
using System.Text.RegularExpressions;

namespace Saltworks.SaltMiner.JobManager.Helpers
{
    public static class ReportFileName
    {
        /// <summary>
        /// Appends "_" and the generation time in Unix seconds, so every report on an engagement
        /// has a distinct name and earlier reports stay attached as history (PBI-077).
        /// </summary>
        public static string AppendTimestamp(string reportName, DateTimeOffset generatedAt)
            => $"{reportName}_{generatedAt.ToUnixTimeSeconds()}";

        public static string GetReportName(string template, EngagementSummary engagement, ILogger logger = null)
        {
            var fileName = template;
            var regex = new Regex(@"\{[^}]*\}");
            var results = regex.Matches(template).Cast<Match>().Select(c => c.Value).ToList();

            foreach(var field in results)
            {
                var fieldValue = field.Replace("{","").Replace("}","");
                string newField = string.Empty;

                if (fieldValue.StartsWith("Attributes"))
                {
                    var property = fieldValue.Replace("Attributes.", "");
                    newField = ResolveAttribute(engagement.Attributes, property, field, logger);
                }
                else if (fieldValue.StartsWith("dt|"))
                {
                    var format = fieldValue.Split("|");
                    newField = DateTime.Now.ToString("yyyy-MM-dd");
                    if (format.Length > 1)
                    {
                        newField = DateTime.Now.ToString(format[1]);
                    }
                }
                else
                {
                    newField = ResolveProperty(engagement, fieldValue, field, logger);
                }

                fileName = fileName.Replace(field, SanitizeFilename(newField));
            }

            return fileName;
        }

        public static string GetReportName(string template, EngagementFull engagement, ILogger logger = null)
        {
            var fileName = template;
            var regex = new Regex(@"\{[^}]*\}");
            var results = regex.Matches(template).Cast<Match>().Select(c => c.Value).ToList();

            foreach (var field in results)
            {
                var fieldValue = field.Replace("{", "").Replace("}", "");
                string newField = null;

                if (fieldValue.StartsWith("Attributes"))
                {
                    var property = fieldValue.Replace("Attributes.", "");
                    newField = ResolveAttribute(engagement.Attributes, property, field, logger);
                }
                else
                {
                    newField = ResolveProperty(engagement, fieldValue, field, logger);
                }

                fileName = fileName.Replace(field, newField);
            }

            return fileName;
        }

        /// <summary>
        /// Looks up an attribute by name. An attribute that is not defined, or has no value, gives an
        /// empty segment and a warning, so one bad placeholder cannot fail the report (PBI-164).
        /// </summary>
        private static string ResolveAttribute(List<TextField> attributes, string name, string placeholder, ILogger logger)
        {
            var value = attributes?.FirstOrDefault(a => a != null && string.Equals(a.Name, name, StringComparison.OrdinalIgnoreCase))?.Value;
            if (value == null)
            {
                logger?.LogWarning("Report file name placeholder {Placeholder} resolved to an empty value: attribute not defined or empty", placeholder);
                return string.Empty;
            }
            return value;
        }

        /// <summary>
        /// Reads a property of the engagement by name. An unknown property or a null value gives an
        /// empty segment and a warning (PBI-164).
        /// </summary>
        private static string ResolveProperty(object engagement, string name, string placeholder, ILogger logger)
        {
            var value = engagement.GetType().GetProperty(name)?.GetValue(engagement, null)?.ToString();
            if (value == null)
            {
                logger?.LogWarning("Report file name placeholder {Placeholder} resolved to an empty value: property unknown or null", placeholder);
                return string.Empty;
            }
            return value;
        }

        private static string SanitizeFilename(string filename)
        {
            // Invalid file name characters
            string pattern = "[<>:\"/\\\\|?*\\x00-\\x1F]";

            // Replace invalid
            string sanitizedFilename = Regex.Replace(filename, pattern, "-");

            // Replace characters at the end if they are a space or period
            if (sanitizedFilename.EndsWith(' ') || sanitizedFilename.EndsWith('.'))
            {
                sanitizedFilename = Regex.Replace(sanitizedFilename, "[ .]$", "-");
            }

            return sanitizedFilename;
        }
    }
}
