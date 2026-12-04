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

﻿using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Saltworks.SaltMiner.ConsoleApp.Core;
using Saltworks.SaltMiner.Core.Entities;
using Saltworks.SaltMiner.DataClient;
using Saltworks.SaltMiner.JobManager.Processor.CleanUp;
using Saltworks.SaltMiner.JobManager.Processor.Engagement;
using Saltworks.SaltMiner.UiApiClient;

namespace Saltworks.SaltMiner.JobManager.Helpers
{
    public class JobService
    {
        private readonly ILogger Logger;
        private readonly IServiceProvider ServiceProvider;
        private readonly UiApiClient.UiApiClient UiApiClient;
        private bool processing = false;

        public JobService
        (
            ILogger<JobService> logger,
            IServiceProvider serviceProvider,
            UiApiClientFactory<JobManager> UiApiClientFactory
        )
        {
            Logger = logger;
            ServiceProvider = serviceProvider;
            UiApiClient = UiApiClientFactory.GetClient();
        }

        public void ProcessJobs(IConsoleAppHostArgs args)
        {
            try
            {
                Logger.LogInformation("Reading job queue");

                if (processing) return;

                var impendingResult = UiApiClient.PollPendingJob();
                var pendingResult = new UiApiClient.Responses.UiDataItemResponse<Job>(impendingResult.Data, impendingResult);

                var rptTemplateProcessor = ServiceProvider.GetRequiredService<ReportTemplateProcessor>();
                var rptTemplateArgs = ReportTemplateRuntimeConfig.GetArgs(false, args.CancelToken);
                rptTemplateProcessor.Run(ReportTemplateRuntimeConfig.FromArgs(rptTemplateArgs), pendingResult);

                var cleanUpProcessor = ServiceProvider.GetRequiredService<CleanUpProcessor>();
                var cleanUpArgs = CleanUpRuntimeConfig.GetArgs(false, args.CancelToken);
                cleanUpProcessor.Run(CleanUpRuntimeConfig.FromArgs(cleanUpArgs));


                if (pendingResult?.Data != null)
                {
                    processing = true;
                    try
                    {
                        Logger.LogInformation("Processing job type {JobType} started", pendingResult.Data.Type);

                        if (pendingResult.Data.Type == Job.JobType.EngagementReport.ToString("g"))
                        {
                            var processor = ServiceProvider.GetRequiredService<ReportProcessor>();
                            var consoleAppArgs = EngagementReportRuntimeConfig.GetArgs(false, args.CancelToken);
                            processor.Run(EngagementReportRuntimeConfig.FromArgs(consoleAppArgs), pendingResult);
                        }
                        if (pendingResult.Data.Type == Job.JobType.PenIssuesImport.ToString("g"))
                        {
                            var processor = ServiceProvider.GetRequiredService<Processor.Issue.ImportProcessor>();
                            processor.Run(PenIssueImportRuntimeConfig.FromArgs(args), pendingResult);
                        }
                        if (pendingResult.Data.Type == Job.JobType.PenTemplateIssuesImport.ToString("g"))
                        {
                            var processor = ServiceProvider.GetRequiredService<Processor.Issue.TemplateImportProcessor>();
                            processor.Run(PenTemplateIssueImportRuntimeConfig.FromArgs(args), pendingResult);
                        }
                        if (pendingResult.Data.Type == Job.JobType.EngagementImport.ToString("g"))
                        {
                            var processor = ServiceProvider.GetRequiredService<ImportProcessor>();
                            processor.Run(EngagementImportRuntimeConfig.FromArgs(args), pendingResult);
                        }

                        processing = false;
                        Logger.LogInformation("Processing job type {JobType} completed", pendingResult.Data.Type);
                    }
                    catch (Exception ex) when (ex is not DataClientException)
                    {
                        // One failed job must not stop the JobManager (PBI-164). The processor has already marked the job Error.
                        processing = false;
                        Logger.LogError(ex, "Job type {JobType} failed and was skipped: [{Type}] {Msg}", pendingResult.Data.Type, ex.GetType().Name, ex.Message);
                        return;
                    }
                }
            }
            catch (DataClientException ex)
            {
                processing = false;
                Logger.LogError(ex, "DataClientException: {Msg}", ex.Message);
            }
            catch (Exception ex)
            {
                processing = false;
                Logger.LogError(ex, "Error in read job queue: {Msg}", ex.Message);
                throw new JobManagerException($"Error in read job queue: [{ex.GetType().Name}] {ex.Message}");
            }
        }
    }
}