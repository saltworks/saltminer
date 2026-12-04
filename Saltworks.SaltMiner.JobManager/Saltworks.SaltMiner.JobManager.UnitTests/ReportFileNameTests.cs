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

using System.Text.RegularExpressions;
using Microsoft.Extensions.Logging;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Saltworks.SaltMiner.JobManager.Helpers;
using Saltworks.SaltMiner.UiApiClient;
using Saltworks.SaltMiner.UiApiClient.ViewModels;

namespace Saltworks.SaltMiner.JobManager.UnitTests;

[TestClass]
public class ReportFileNameTests
{
    // 2026-09-29 15:13:30 UTC is 1790694810 in Unix seconds.
    private static readonly DateTimeOffset GeneratedAt = new(2026, 9, 29, 15, 13, 30, TimeSpan.Zero);

    [TestMethod]
    public void AppendTimestamp_UnixSeconds()
    {
        var reportName = ReportFileName.AppendTimestamp("Acme_7f67", GeneratedAt);

        Assert.AreEqual("Acme_7f67_1790694810", reportName);
        Assert.IsTrue(Regex.IsMatch(reportName, @"_\d{10}$"));

        // The generator writes {reportName}.docx and names the PDF from the .docx stem.
        var docx = $"{reportName}.docx";
        var pdf = $"{Path.GetFileNameWithoutExtension(docx)}.pdf";
        Assert.AreEqual("Acme_7f67_1790694810.docx", docx);
        Assert.AreEqual("Acme_7f67_1790694810.pdf", pdf);
    }

    [TestMethod]
    public void AppendTimestamp_FallbackName()
    {
        Assert.AreEqual("Report-7f67_1790694810", ReportFileName.AppendTimestamp("Report-7f67", GeneratedAt));
    }

    private static EngagementSummary Summary() => new()
    {
        Id = "eng1", Name = "Acme", Customer = null,
        Attributes = [new TextField { Name = "Region", Value = "EU" }]
    };

    private static EngagementFull Full() => new()
    {
        Id = "eng1", Name = "Acme", Customer = null,
        Attributes = [new TextField { Name = "Region", Value = "EU" }]
    };

    [TestMethod]
    public void GetReportName_UnknownAttribute_Summary()
        => Assert.AreEqual("_eng1", ReportFileName.GetReportName("{Attributes.NoSuchAttr}_{Id}", Summary()));

    [TestMethod]
    public void GetReportName_UnknownAttribute_Full()
        => Assert.AreEqual("_eng1", ReportFileName.GetReportName("{Attributes.NoSuchAttr}_{Id}", Full()));

    [TestMethod]
    public void GetReportName_UnknownProperty_Summary()
        => Assert.AreEqual("_eng1", ReportFileName.GetReportName("{NoSuchProperty}_{Id}", Summary()));

    [TestMethod]
    public void GetReportName_UnknownProperty_Full()
        => Assert.AreEqual("_eng1", ReportFileName.GetReportName("{NoSuchProperty}_{Id}", Full()));

    [TestMethod]
    public void GetReportName_NullProperty_Summary()
        => Assert.AreEqual("_eng1", ReportFileName.GetReportName("{Customer}_{Id}", Summary()));

    [TestMethod]
    public void GetReportName_NullProperty_Full()
        => Assert.AreEqual("_eng1", ReportFileName.GetReportName("{Customer}_{Id}", Full()));

    [TestMethod]
    public void GetReportName_Default_Summary()
        => Assert.AreEqual("Acme_eng1", ReportFileName.GetReportName("{Name}_{Id}", Summary()));

    [TestMethod]
    public void GetReportName_Default_Full()
        => Assert.AreEqual("Acme_eng1", ReportFileName.GetReportName("{Name}_{Id}", Full()));

    [TestMethod]
    public void GetReportName_KnownAttribute_BothOverloads()
    {
        Assert.AreEqual("EU_eng1", ReportFileName.GetReportName("{Attributes.Region}_{Id}", Summary()));
        Assert.AreEqual("EU_eng1", ReportFileName.GetReportName("{Attributes.Region}_{Id}", Full()));
    }

    private sealed class CapturingLogger : ILogger
    {
        public List<(LogLevel Level, string Text)> Entries { get; } = [];
        public IDisposable BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(LogLevel logLevel) => true;
        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception exception, Func<TState, Exception, string> formatter)
            => Entries.Add((logLevel, formatter(state, exception)));
    }

    [TestMethod]
    public void GetReportName_UnknownAttribute_LogsOneWarning_Summary()
    {
        var logger = new CapturingLogger();
        Assert.AreEqual("_eng1", ReportFileName.GetReportName("{Attributes.NoSuchAttr}_{Id}", Summary(), logger));
        var warnings = logger.Entries.Where(e => e.Level == LogLevel.Warning).ToList();
        Assert.AreEqual(1, warnings.Count);
        StringAssert.Contains(warnings[0].Text, "Attributes.NoSuchAttr");
    }

    [TestMethod]
    public void GetReportName_UnknownAttribute_LogsOneWarning_Full()
    {
        var logger = new CapturingLogger();
        Assert.AreEqual("_eng1", ReportFileName.GetReportName("{Attributes.NoSuchAttr}_{Id}", Full(), logger));
        var warnings = logger.Entries.Where(e => e.Level == LogLevel.Warning).ToList();
        Assert.AreEqual(1, warnings.Count);
        StringAssert.Contains(warnings[0].Text, "Attributes.NoSuchAttr");
    }

    [TestMethod]
    public void GetReportName_ResolvedPlaceholders_LogNothing()
    {
        var logger = new CapturingLogger();
        ReportFileName.GetReportName("{Name}_{Id}_{Attributes.Region}", Summary(), logger);
        Assert.AreEqual(0, logger.Entries.Count);
    }
}
