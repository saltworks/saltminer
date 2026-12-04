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

using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Saltworks.SaltMiner.Ui.Api.Contexts;
using Saltworks.SaltMiner.Ui.Api.Controllers;
using Saltworks.SaltMiner.Ui.Api.Models;
using Saltworks.SaltMiner.UiApiClient.Responses;
using System.Runtime.CompilerServices;

namespace Saltworks.SaltMiner.Ui.UnitTests
{
    [TestClass]
    public class FileControllerTests
    {
        // Created without running any constructor, because the real FileContext constructor resolves live services.
        private sealed class MissingFileContext : FileContext
        {
            public MissingFileContext() : base(null, null) { }

            public override UiDataItemResponse<string> SearchFile(string fileId) => new(null);
        }

        [TestMethod]
        public void Download_MissingFile_ReturnsNotFound()
        {
            var context = (MissingFileContext)RuntimeHelpers.GetUninitializedObject(typeof(MissingFileContext));
            var controller = new FileController(context, NullLogger<FileController>.Instance, new UiApiConfig());

            var result = controller.Download("00000000000000000000000000000000.png");

            Assert.IsInstanceOfType<NotFoundResult>(result);
            Assert.AreEqual(404, ((NotFoundResult)result).StatusCode);
        }
    }
}
