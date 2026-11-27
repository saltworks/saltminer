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

# Audits a source's raw (adapter) indices against its final saltminer indices, reporting:
#   1. asset (project version / release) docs missing from the final asset index
#   2. issue count mismatches
#   3. scan count mismatches
#   4. duplicated docs in the final asset index (more than one doc per source id)

# Usage:  python RunUtilAuditFinalIndices.py [SSC|FOD]
#         (defaults to SOURCE below when no argument given)

import csv
import logging
import os
import sys
import time

from Core.Application import Application

# -- which source profile to audit (override with a command line argument) --
SOURCE = "SSC"

# -- fields shared by all final saltminer indices --------------------------
FINAL_ID_FIELD = "saltminer.asset.source_id"         # source id on final asset/issue/scan docs
FINAL_NAME_FIELD = "saltminer.asset.name"
FINAL_VERSION_FIELD = "saltminer.asset.version"
FINAL_SEVERITY_FIELD = "vulnerability.severity"      # final issue severity
FINAL_SEVERITY_EXCLUDE = [ "Zero", "NoScan" ]        # placeholder issues, excluded from counts

# -- per-source profiles ---------------------------------------------------
# masterExtraFields are dotted _source paths pulled onto the "missing" report.
PROFILES = {
    "SSC": {
        "outPrefix": "UtilAuditSsc",
        # raw (adapter) indices
        "masterIndex": "sscprojects",
        "masterIdField": "id",
        "masterProjectField": "project.name",
        "masterVersionField": "name",
        "masterQueryFilter": None,                   # e.g. { "term": { "active": { "value": 1 } } }
        "masterExtraFields": [
            ( "currentState.attentionRequired", "currentState.attentionRequired" ),
            ( "currentState.lastFprUploadDate", "currentState.lastFprUploadDate" ),
            ( "currentState.analysisResultsExist", "currentState.analysisResultsExist" )
        ],
        "srcIssueIndex": "sscprojissues",
        "srcIssueIdField": "projectVersionId",
        "srcIssueExcludeField": "friority",
        "srcIssueExclude": [ "Zero" ],
        "srcScanIndex": "sscprojscans",
        "srcScanIdField": "projectVersionId",
        "srcScanExcludeField": None,
        "srcScanExclude": [],
        # final saltminer indices
        "assetIndex": "assets_app_saltworks.ssc_ssc1",
        "issueIndex": "issues_app_saltworks.ssc_ssc1",
        "scanIndex": "scans_app_saltworks.ssc_ssc1"
    },
    "FOD": {
        "outPrefix": "UtilAuditFod",
        "masterIndex": "fodreleases",
        "masterIdField": "releaseId",
        "masterProjectField": "applicationName",
        "masterVersionField": "releaseName",
        "masterQueryFilter": None,
        "masterExtraFields": [
            ( "currentAnalysisStatusType", "currentAnalysisStatusType" ),
            ( "staticScanDate", "staticScanDate" ),
            ( "dynamicScanDate", "dynamicScanDate" ),
            ( "issueCount", "issueCount" )
        ],
        "srcIssueIndex": "fodrelissues",
        "srcIssueIdField": "releaseId",
        "srcIssueExcludeField": None,                # e.g. "severityString"
        "srcIssueExclude": [],
        "srcScanIndex": "fodscans",
        "srcScanIdField": "releaseId",
        "srcScanExcludeField": None,
        "srcScanExclude": [],
        "assetIndex": "assets_app_saltworks.fod_fod1",
        "issueIndex": "issues_app_saltworks.fod_fod1",
        "scanIndex": "scans_app_saltworks.fod_fod1"
    }
}

# -- run params ------------------------------------------------------------
BATCH_SIZE = 1000                                    # scroll batch / terms query batch size
AGG_PAGE_SIZE = 1000                                 # composite aggregation page size
REPORT_EVERY = 5000                                  # progress log interval
MAX_DUPLICATE_IDS = 10                               # doc _ids listed per duplicated source id
# --------------------------------------------------------------------------

for arg in sys.argv[1:]:
    if arg.upper() in PROFILES:
        SOURCE = arg.upper()

if SOURCE not in PROFILES:
    raise ValueError(f"Unknown source '{SOURCE}' - expected one of: {', '.join(sorted(PROFILES))}")

P = PROFILES[SOURCE]
OUT_MISSING = P["outPrefix"] + "Missing.csv"
OUT_ISSUE_COUNTS = P["outPrefix"] + "IssueCountMismatches.csv"
OUT_SCAN_COUNTS = P["outPrefix"] + "ScanCountMismatches.csv"
OUT_DUPLICATE_ASSETS = P["outPrefix"] + "AssetsDuplicated.csv"

MASTER_QUERY = {
    "_source": [ P["masterIdField"], P["masterProjectField"], P["masterVersionField"] ] + [ f[1] for f in P["masterExtraFields"] ],
    "sort": [ { P["masterIdField"]: "asc" } ]
}
if P["masterQueryFilter"]:
    MASTER_QUERY["query"] = P["masterQueryFilter"]

MISSING_COLUMNS = [ "id", "project_name", "version_name" ] + [ f[0] for f in P["masterExtraFields"] ]
ISSUE_COUNT_COLUMNS = [ "id", "project_name", "version_name", "source_issue_count", "saltminer_issue_count", "difference" ]
SCAN_COUNT_COLUMNS = [ "id", "project_name", "version_name", "source_scan_count", "saltminer_scan_count", "difference" ]
DUPLICATE_COLUMNS = [ "source_id", "project_name", "version_name", "doc_count", "doc_ids" ]

app = Application()
es = app.GetElasticClient()

# source id -> (project/application name, version/release name), populated as we go
names = {}

def GetNested(source, path):
    ''' Walks a dotted path through a _source dict, tolerating nested-mapped single-element lists '''
    val = source
    for part in path.split("."):
        if isinstance(val, list):
            val = val[0] if val else None
        if not isinstance(val, dict):
            return None
        val = val.get(part)
    if isinstance(val, list):
        val = val[0] if val else None
    return val

def RememberNames(docId, source):
    names[docId] = (GetNested(source, P["masterProjectField"]) or "", GetNested(source, P["masterVersionField"]) or "")

def NamesFor(docId):
    return names.get(docId, ("", ""))

def ResolveNames(ids):
    ''' Batch-fetches project/version names for any ids not already known '''
    unknown = [i for i in ids if i not in names]
    for start in range(0, len(unknown), BATCH_SIZE):
        chunk = unknown[start:start + BATCH_SIZE]
        query = {
            "query": { "terms": { P["masterIdField"]: chunk } },
            "_source": [ P["masterIdField"], P["masterProjectField"], P["masterVersionField"] ],
            "sort": [ { P["masterIdField"]: "asc" } ]
        }
        with es.SearchScroll(P["masterIndex"], query, BATCH_SIZE, scrollTimeout=None) as scroller:
            for hit in scroller.Generator():
                source = hit["_source"]
                docId = GetNested(source, P["masterIdField"])
                if docId is not None:
                    RememberNames(str(docId), source)
    # end for

def CompositeBuckets(index, field, query=None, subAggs=None, aggName="grp"):
    ''' Pages a composite terms aggregation, yielding every bucket (no 10k bucket ceiling) '''
    after = None
    while True:
        composite = { "sources": [ { "key": { "terms": { "field": field } } } ], "size": AGG_PAGE_SIZE }
        if after:
            composite["after"] = after
        agg = { "composite": composite }
        if subAggs:
            agg["aggs"] = subAggs
        body = { "size": 0, "aggs": { aggName: agg } }
        if query:
            body["query"] = query
        response = es.Search(index, body, size=0, navToData=False)
        if not response or "aggregations" not in response:
            return
        result = response["aggregations"][aggName]
        buckets = result.get("buckets", [])
        if not buckets:
            return
        for bucket in buckets:
            yield bucket
        after = result.get("after_key")
        if not after:
            return
    # end while

def CountsById(index, field, excludeField=None, excludeValues=None):
    ''' Returns { source id: doc count } for an index, optionally excluding a set of term values '''
    query = None
    if excludeField and excludeValues:
        query = { "bool": { "must_not": [ { "terms": { excludeField: excludeValues } } ] } }
    counts = {}
    for bucket in CompositeBuckets(index, field, query):
        counts[str(bucket["key"]["key"])] = bucket["doc_count"]
        if len(counts) % REPORT_EVERY == 0:
            logging.info("Counted %s source ids in %s", len(counts), index)
    logging.info("Counted %s source ids in %s", len(counts), index)
    return counts

def FindExistingIds(ids):
    ''' Returns the subset of the given ids that DO exist in the final asset index '''
    found = set()
    query = {
        "query": { "terms": { FINAL_ID_FIELD: ids } },
        "_source": [ FINAL_ID_FIELD ],
        "sort": [ { FINAL_ID_FIELD: "asc" } ]
    }
    with es.SearchScroll(P["assetIndex"], query, BATCH_SIZE, scrollTimeout=None) as scroller:
        for hit in scroller.Generator():
            val = GetNested(hit["_source"], FINAL_ID_FIELD)
            if val is not None:
                found.add(str(val))
    return found

def AuditMissingAssets():
    ''' Source docs with no matching doc in the final asset index '''
    logging.info("Audit 1: %s docs missing from %s", P["masterIndex"], P["assetIndex"])
    total = 0
    missing = 0
    batch = []

    with open(OUT_MISSING, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(MISSING_COLUMNS)

        def ProcessBatch(rows):
            nonlocal missing
            if not rows:
                return
            existing = FindExistingIds([r[0] for r in rows])
            for docId, source in rows:
                if docId in existing:
                    continue
                missing += 1
                projectName, versionName = NamesFor(docId)
                extras = [ GetNested(source, f[1]) for f in P["masterExtraFields"] ]
                writer.writerow([ docId, projectName, versionName ] + [ "" if e is None else e for e in extras ])
            # end for
        # end def

        with es.SearchScroll(P["masterIndex"], MASTER_QUERY, BATCH_SIZE, scrollTimeout=None) as scroller:
            for hit in scroller.Generator():
                source = hit["_source"]
                docId = GetNested(source, P["masterIdField"])
                if docId is None:
                    logging.warning("Skipping %s doc '%s' - no '%s' field", P["masterIndex"], hit.get("_id"), P["masterIdField"])
                    continue
                docId = str(docId)
                RememberNames(docId, source)
                batch.append((docId, source))
                total += 1
                if len(batch) >= BATCH_SIZE:
                    ProcessBatch(batch)
                    batch = []
                if total % REPORT_EVERY == 0:
                    logging.info("Processed %s %s docs, %s missing so far", total, P["masterIndex"], missing)
            # end for
        # end with
        ProcessBatch(batch)
    # end with

    logging.info("Audit 1 complete: %s source docs, %s missing -> %s", total, missing, OUT_MISSING)
    return missing

def AuditCountMismatches(auditNo, label, srcIndex, srcField, srcExcludeField, srcExclude,
                         smIndex, smField, smExcludeField, smExclude, outFile, columns):
    ''' Source ids whose filtered doc count differs between a raw index and its final counterpart '''
    logging.info("Audit %s: %s count mismatches between %s and %s", auditNo, label, srcIndex, smIndex)
    srcCounts = CountsById(srcIndex, srcField, srcExcludeField, srcExclude)
    smCounts = CountsById(smIndex, smField, smExcludeField, smExclude)

    allIds = sorted(set(srcCounts) | set(smCounts))
    mismatched = [i for i in allIds if srcCounts.get(i, 0) != smCounts.get(i, 0)]
    ResolveNames(mismatched)

    with open(outFile, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(columns)
        for docId in mismatched:
            srcCount = srcCounts.get(docId, 0)
            smCount = smCounts.get(docId, 0)
            projectName, versionName = NamesFor(docId)
            writer.writerow([ docId, projectName, versionName, srcCount, smCount, smCount - srcCount ])
        # end for
    # end with

    logging.info("Audit %s complete: %s source ids compared, %s %s count mismatches -> %s",
                 auditNo, len(allIds), len(mismatched), label, outFile)
    return len(mismatched)

DUPLICATE_AUDIT_NO = 4

def AuditDuplicateAssets():
    ''' Final asset docs sharing a source id (there should be exactly one per project version / release) '''
    logging.info("Audit %s: duplicate %s docs by %s", DUPLICATE_AUDIT_NO, P["assetIndex"], FINAL_ID_FIELD)

    # pass 1 - page every source id bucket, keeping only those with more than one doc
    total = 0
    dupCounts = {}
    for bucket in CompositeBuckets(P["assetIndex"], FINAL_ID_FIELD):
        total += 1
        if bucket["doc_count"] > 1:
            dupCounts[str(bucket["key"]["key"])] = bucket["doc_count"]
        if total % REPORT_EVERY == 0:
            logging.info("Checked %s asset source ids, %s duplicated so far", total, len(dupCounts))
    logging.info("Checked %s asset source ids, %s duplicated", total, len(dupCounts))

    # pass 2 - pull the offending docs (ids + names) in batches, so top_hits never runs over the whole index
    dupIds = sorted(dupCounts)
    docs = {}
    for start in range(0, len(dupIds), BATCH_SIZE):
        chunk = dupIds[start:start + BATCH_SIZE]
        query = {
            "query": { "terms": { FINAL_ID_FIELD: chunk } },
            "_source": [ FINAL_ID_FIELD, FINAL_NAME_FIELD, FINAL_VERSION_FIELD ],
            "sort": [ { FINAL_ID_FIELD: "asc" } ]
        }
        with es.SearchScroll(P["assetIndex"], query, BATCH_SIZE, scrollTimeout=None) as scroller:
            for hit in scroller.Generator():
                sourceId = GetNested(hit["_source"], FINAL_ID_FIELD)
                if sourceId is None:
                    continue
                docs.setdefault(str(sourceId), []).append(hit)
    # end for

    ResolveNames(dupIds)

    with open(OUT_DUPLICATE_ASSETS, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(DUPLICATE_COLUMNS)
        for sourceId in dupIds:
            hits = docs.get(sourceId, [])
            projectName, versionName = NamesFor(sourceId)
            if not projectName and hits:
                projectName = GetNested(hits[0]["_source"], FINAL_NAME_FIELD) or ""
                versionName = GetNested(hits[0]["_source"], FINAL_VERSION_FIELD) or ""
            writer.writerow([
                sourceId,
                projectName,
                versionName,
                dupCounts[sourceId],
                " ".join(h["_id"] for h in hits[:MAX_DUPLICATE_IDS])
            ])
        # end for
    # end with

    logging.info("Audit %s complete: %s asset source ids, %s duplicated -> %s", DUPLICATE_AUDIT_NO, total, len(dupIds), OUT_DUPLICATE_ASSETS)
    return len(dupIds)

logging.info("%s final index audit starting", SOURCE)
start = time.perf_counter()

results = [
    ( "source docs missing from " + P["assetIndex"], AuditMissingAssets(), OUT_MISSING ),
    ( "issue count mismatches", AuditCountMismatches(
        2, "issue", P["srcIssueIndex"], P["srcIssueIdField"], P["srcIssueExcludeField"], P["srcIssueExclude"],
        P["issueIndex"], FINAL_ID_FIELD, FINAL_SEVERITY_FIELD, FINAL_SEVERITY_EXCLUDE,
        OUT_ISSUE_COUNTS, ISSUE_COUNT_COLUMNS), OUT_ISSUE_COUNTS ),
    ( "scan count mismatches", AuditCountMismatches(
        3, "scan", P["srcScanIndex"], P["srcScanIdField"], P["srcScanExcludeField"], P["srcScanExclude"],
        P["scanIndex"], FINAL_ID_FIELD, None, None,
        OUT_SCAN_COUNTS, SCAN_COUNT_COLUMNS), OUT_SCAN_COUNTS ),
    ( "duplicated asset source ids", AuditDuplicateAssets(), OUT_DUPLICATE_ASSETS )
]

width = max(len(r[0]) for r in results)
logging.info("===== %s final index audit summary =====", SOURCE)
for label, count, outFile in results:
    logging.info("  %s : %6s %s  (%s)", label.ljust(width), count, "***" if count else "ok ", outFile)
logging.info("===== %s total problem rows found =====", sum(r[1] for r in results))
logging.info("Output directory: %s", os.path.abspath(os.getcwd()))
logging.info("%s final index audit complete: %s seconds", SOURCE, time.perf_counter() - start)
