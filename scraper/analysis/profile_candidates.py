#!/usr/bin/env python3
"""Read-only streaming profile of raw candidate JSONL; writes reports separately.

Flags are descriptive heuristics, never relevance decisions. Python stdlib only.
"""
import argparse
import collections
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import random
import re
import statistics

EXPLICIT = re.compile(r'(?<!\w)(?:ml[-_ ]?kem(?:[-_ ]?\d+)?|ml[-_ ]?dsa(?:[-_ ]?\d+)?|slh[-_ ]?dsa|fn[-_ ]?dsa|frodokem|sntrup761|classic[-_ ]?mceliece|liboqs|oqs[-_ ]provider|pqclean|pqcrypto|oqs_kem|oqs_sig|fips[-_ ]?(?:203|204|205)|post[-_ ]?quantum|quantum[-_ ]?(?:safe|resistant)|x25519mlkem768|x25519kyber768)(?!\w)', re.I)
DEPENDENCY = re.compile(r'^(?:build(?:\([^)]*\))?:\s*|chore(?:\([^)]*\))?:\s*)?(?:bump\b|update\s+(?:dependency|dependencies|.*\s+to\s+v?\d)|upgrade\s+.*\s+to\s+v?\d)|\b(?:deps|dependencies)\b', re.I)
TITLE_CATEGORIES = {
    'dependency_update_title': DEPENDENCY,
    'fix_title': re.compile(r'\b(?:fix|fixes|fixed|bug|regression|revert)\b', re.I),
    'test_title': re.compile(r'\b(?:test|tests|testing|fuzz|fuzzing|acvp|wycheproof)\b', re.I),
    'documentation_title': re.compile(r'\b(?:docs|documentation|readme|document)\b', re.I),
}
BOT_ACCOUNTS = {'dependabot', 'renovate', 'github-actions', 'snyk-bot', 'dependabot-preview', 'greenkeeper', 'pyup-bot'}


def pct(n, total):
    return round(100 * n / total, 3) if total else 0


def numeric_summary(values):
    if not values:
        return {'count': 0}
    values = sorted(values)
    def quantile(q):
        pos = (len(values) - 1) * q
        lo = math.floor(pos)
        return values[lo] + (values[math.ceil(pos)] - values[lo]) * (pos - lo)
    return {'count': len(values), 'min': values[0], 'median': quantile(.5),
            'p75': quantile(.75), 'p90': quantile(.9), 'p95': quantile(.95),
            'p99': quantile(.99), 'max': values[-1], 'mean': statistics.fmean(values)}


def write_csv(path, fields, rows):
    with path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--in', dest='source', required=True, type=Path)
    parser.add_argument('--out-dir', required=True, type=Path)
    args = parser.parse_args()
    source, out = args.source.resolve(), args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    before = source.stat()
    digest = hashlib.sha256()
    counts = collections.Counter()
    distributions = collections.defaultdict(collections.Counter)
    numeric = collections.defaultdict(list)
    keys, ids, owners = set(), set(), set()
    repos = {}
    monthly = collections.defaultdict(collections.Counter)
    missing = collections.Counter()
    present = collections.Counter()
    audit = collections.defaultdict(list)
    rng = random.Random(20260918)
    min_merged, max_merged = None, None
    fields = ['repo','number','instance_id','title','body','author','primaryLanguage','mergedAt','createdAt',
              'base_commit','prUrl','repoLicenseSpdxId','matchedKeywords','labels','comments','reviews',
              'linkedIssues','patch','test_patch','raw_patch','files']
    numeric_fields = ['additions','deletions','changedFiles','commitCount','commentCount','reviewCount','linkedIssueCount']
    with source.open('rb') as f:
        for line_number, raw in enumerate(f, 1):
            digest.update(raw)
            if not raw.strip():
                counts['blank_lines'] += 1
                continue
            try:
                row = json.loads(raw)
                if not isinstance(row, dict):
                    raise ValueError('record is not an object')
            except (ValueError, UnicodeDecodeError) as exc:
                raise ValueError(f'Invalid JSON record on line {line_number}: {exc}') from exc
            counts['rows'] += 1
            repo = row.get('repo') or '(missing)'
            number = row.get('number')
            key = (repo.casefold(), number)
            if key in keys: counts['duplicate_pr_rows'] += 1
            keys.add(key)
            if row.get('instance_id'):
                if row['instance_id'] in ids: counts['duplicate_instance_ids'] += 1
                ids.add(row['instance_id'])
            owners.add(repo.split('/')[0].casefold())
            for field in fields:
                if field not in row: missing[field] += 1
                if row.get(field) not in (None, '', [], {}): present[field] += 1
            title, body = row.get('title') or '', row.get('body') or ''
            explicit = bool(EXPLICIT.search(title + '\n' + body))
            matched = sorted(set(row.get('matchedKeywords') or []))
            author = row.get('author') or '(missing)'
            bot = author.lower().endswith('[bot]') or author.lower() in BOT_ACCOUNTS
            dep = bool(DEPENDENCY.search(title))
            counts['explicit_pqc_text_marker'] += explicit
            counts['no_stored_keyword_match'] += not bool(matched)
            counts['bot_like_author'] += bot
            counts['dependency_title_and_explicit_marker'] += dep and explicit
            counts['explicit_marker_and_bot_author'] += explicit and bot
            for label, pattern in TITLE_CATEGORIES.items(): counts[label] += bool(pattern.search(title))
            evidence = 'explicit_title_body_marker' if explicit else ('stored_match_only' if matched else 'no_local_keyword_evidence')
            distributions['evidence'][evidence] += 1
            sample = {'repo':repo, 'number':number, 'title':title, 'url':row.get('prUrl'), 'evidence':evidence}
            n = distributions['evidence'][evidence]
            if len(audit[evidence]) < 20: audit[evidence].append(sample)
            else:
                j = rng.randrange(n)
                if j < 20: audit[evidence][j] = sample
            lang = row.get('primaryLanguage') or '(unknown)'
            distributions['languages'][lang] += 1
            distributions['authors'][author] += 1
            distributions['licenses'][row.get('repoLicenseSpdxId') or '(unknown)'] += 1
            distributions['keywords'].update(matched)
            # Search query terms describe provenance, not terms verified in a PR.
            distributions['query_terms'].update(set(row.get('chunkKeywords') or []))
            distributions['labels'].update(set(row.get('labels') or []))
            merged = row.get('mergedAt')
            month, year = (merged[:7], merged[:4]) if merged else ('(missing)', '(missing)')
            distributions['years'][year] += 1
            monthly[month].update({'candidates':1, 'explicit_text_marker':int(explicit), 'bot_like_author':int(bot), 'dependency_title':int(dep)})
            if merged:
                min_merged = min(min_merged, merged) if min_merged else merged
                max_merged = max(max_merged, merged) if max_merged else merged
            r = repos.setdefault(repo.casefold(), {'repo':repo, 'candidates':0, 'explicit_text_marker':0,
                    'bot_like_author':0, 'dependency_title':0, 'snapshot_at':'', 'language':lang,
                    'stars':None, 'archived':None, 'fork':None})
            r['candidates'] += 1
            r['explicit_text_marker'] += explicit
            r['bot_like_author'] += bot
            r['dependency_title'] += dep
            stamp = row.get('repoUpdatedAt') or ''
            if stamp >= r['snapshot_at']:
                r.update(snapshot_at=stamp, language=lang, stars=row.get('repoStars'),
                         archived=row.get('repoIsArchived'), fork=row.get('repoIsFork'))
            for field in numeric_fields:
                value = row.get(field)
                if isinstance(value, (int,float)) and not isinstance(value,bool) and math.isfinite(value):
                    numeric[field].append(value)
                    if value < 0: counts['negative_' + field] += 1
                    if value > 0: counts['positive_' + field] += 1
            if all(isinstance(row.get(k),(int,float)) for k in ['additions','deletions']):
                numeric['changedLines'].append(row['additions']+row['deletions'])
            if row.get('createdAt') and merged:
                try:
                    days = (datetime.fromisoformat(merged.replace('Z','+00:00')) - datetime.fromisoformat(row['createdAt'].replace('Z','+00:00'))).total_seconds()/86400
                    if days >= 0: numeric['daysToMerge'].append(days)
                    else: counts['negative_merge_duration'] += 1
                except ValueError: counts['invalid_date_values'] += 1
            counts['issue_fetch_complete'] += row.get('issue_fetch_complete') is True
            counts['patch_fetch_complete'] += row.get('patch_fetch_complete') is True
            counts['linked_issue_reference_count'] += len(row.get('linkedIssues') or [])
            counts['linked_issue_bodies_nonempty'] += sum(bool(i.get('body')) for i in row.get('linkedIssues') or [])
            counts['rows_more_comments_than_fetched'] += (row.get('commentCount') or 0) > len(row.get('comments') or [])
            counts['rows_more_reviews_than_fetched'] += (row.get('reviewCount') or 0) > len(row.get('reviews') or [])
            counts['rows_more_issue_links_than_fetched'] += (row.get('linkedIssueCount') or 0) > len(row.get('linkedIssues') or [])
            if counts['rows'] % 50000 == 0: print(f"Profiled {counts['rows']:,} candidates", flush=True)
    after = source.stat()
    if (before.st_size,before.st_mtime_ns) != (after.st_size,after.st_mtime_ns):
        raise RuntimeError('Input changed while profiling; rerun against a stable snapshot')
    total = counts['rows']
    repo_rows = sorted(repos.values(), key=lambda r:(-r['candidates'],r['repo']))
    repo_langs = collections.Counter(r['language'] for r in repo_rows)
    counts.update(unique_prs=len(keys), unique_repositories=len(repos), unique_repo_owners=len(owners),
                  unique_authors=len(set(distributions['authors'])-{'(missing)'}),
                  archived_repositories=sum(r['archived'] is True for r in repo_rows),
                  fork_repositories=sum(r['fork'] is True for r in repo_rows))
    summary = {'generated_at':datetime.now(timezone.utc).isoformat(),
               'source':{'path':str(source),'size_bytes':after.st_size,'sha256':digest.hexdigest()},
               'counts':dict(counts), 'merged_range':{'first':min_merged,'last':max_merged},
               'numeric':{k:numeric_summary(v) for k,v in numeric.items()},
               'concentration':{f'top_{n}_repo_percent':pct(sum(r['candidates'] for r in repo_rows[:n]),total) for n in (1,10,100)},
               'distributions':{k:dict(v.most_common()) for k,v in distributions.items() if k not in ('authors',)},
               'top_repositories':repo_rows[:25], 'top_authors':distributions['authors'].most_common(25),
               'methods':{'percent_denominator':'All valid candidate rows unless stated otherwise; overlapping flags need not sum to 100%.',
                          'explicit_marker_regex':EXPLICIT.pattern, 'dependency_title_regex':DEPENDENCY.pattern,
                          'bot_rule':'Author ends in [bot] or matches one of: '+', '.join(sorted(BOT_ACCOUNTS)),
                          'repository_snapshot':'For each repository, use metadata from row with greatest repoUpdatedAt; snapshots are not historical attributes at PR merge time.',
                          'quantiles':'Linear interpolation at (n-1)*q; merge duration is calendar time, not effort.',
                          'audit_sample':'Uniform reservoir sample of up to 20 rows per evidence category, seed 20260918; categories are not relevance labels.'}}
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    write_csv(out/'repositories.csv',list(repo_rows[0]),repo_rows)
    for name,counter in distributions.items():
        write_csv(out/(name+'.csv'),['value','candidates','percent_of_candidates'],
                  [{'value':k,'candidates':v,'percent_of_candidates':pct(v,total)} for k,v in counter.most_common()])
    write_csv(out/'monthly.csv',['month','candidates','explicit_text_marker','bot_like_author','dependency_title'],
              [{'month':k,**v} for k,v in sorted(monthly.items())])
    write_csv(out/'repository_languages.csv',['language','repositories','percent_of_repositories'],
              [{'language':k,'repositories':v,'percent_of_repositories':pct(v,len(repos))} for k,v in repo_langs.most_common()])
    write_csv(out/'field_coverage.csv',['field','nonempty_rows','nonempty_percent','missing_key_rows'],
              [{'field':k,'nonempty_rows':present[k],'nonempty_percent':pct(present[k],total),'missing_key_rows':missing[k]} for k in fields])
    write_csv(out/'audit_sample.csv',['repo','number','title','url','evidence'],[row for group in audit.values() for row in group])
    cap_log = source.parent/'unfiltered/collector.log'
    cap_lines = []
    if cap_log.exists():
        cap_lines = [line.rstrip() for line in cap_log.open() if 'cannot be subdivided further' in line]
    (out/'search_cap_warnings.txt').write_text('\n'.join(cap_lines)+'\n')
    summary['collection_log_cap_warning_occurrences'] = len(cap_lines)
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    lines = ['# Candidate dataset analytics', '', f"Generated: {summary['generated_at']}", '',
             '**Scope:** All raw keyword-search candidates. No records were filtered or enriched. These statistics do not describe a validated PQC corpus.', '',
             '| Measure | Result |','|---|---:|',f'| Candidate rows | {total:,} |',
             f"| Unique PRs (case-normalized repository + number) | {len(keys):,} |",
             f'| Repositories (case-insensitive names) | {len(repos):,} |',f"| Authors with known login | {counts['unique_authors']:,} |",
             f"| Duplicate PR rows | {counts['duplicate_pr_rows']:,} |",
             f'| Input size (decimal GB) | {after.st_size/1e9:.2f} |',
             f'| Earliest observed merge | {min_merged} |',f'| Latest observed merge | {max_merged} |','',
             '## Search evidence and potential noise','',
             'These flags identify records to inspect, not true/false relevance. A title/body marker can occur in a dependency changelog, quoted material, or an unrelated mention. A missing local match can reflect a match in an uncollected comment. Stored matches can include repository names and linked-issue titles, and may be carried forward across refreshes.', '',
             '| Indicator | Candidates | Percent |','|---|---:|---:|']
    for k,label in [('explicit_pqc_text_marker','Explicit PQC marker in title/body'),('no_stored_keyword_match','No stored matched keyword'),('bot_like_author','Bot-like author login'),('dependency_update_title','Dependency-related title'),('dependency_title_and_explicit_marker','Dependency-related title AND explicit marker'),('fix_title','Fix-related title'),('test_title','Test-related title')]:
        lines.append(f'| {label} | {counts[k]:,} | {pct(counts[k],total):.2f}% |')
    lines += ['', 'Title categories overlap. Bot detection is a login heuristic, not a complete identification of automation.', '', '## Leading repositories', '', '| Repository | Candidates | Explicit title/body markers |','|---|---:|---:|']
    for r in repo_rows[:15]: lines.append(f"| {r['repo']} | {r['candidates']:,} | {r['explicit_text_marker']:,} |")
    lines += ['',f"Top 10 repositories account for {summary['concentration']['top_10_repo_percent']:.2f}% of candidate rows.",'', '## Repository primary languages (weighted by PR count)', '', '| Language | Candidates | Percent |','|---|---:|---:|']
    for k,v in distributions['languages'].most_common(12): lines.append(f'| {k} | {v:,} | {pct(v,total):.2f}% |')
    lines += ['', 'Primary language describes the repository, not the files changed by an individual PR. See repository_languages.csv for one vote per repository.', '', '## Merge years', '', '| Year | Candidates | Percent |','|---|---:|---:|']
    for k,v in sorted(distributions['years'].items()): lines.append(f'| {k} | {v:,} | {pct(v,total):.2f}% |')
    lines += ['', 'The latest year is partial, and keyword/query limits and refresh timing prevent interpreting raw counts as ecosystem adoption trends.', '', '## PR characteristics', '', '| Measure | Valid rows | Median | 90th percentile | Mean |','|---|---:|---:|---:|---:|']
    for k,v in summary['numeric'].items():
        lines.append(f"| {k} | {v['count']:,} | {v.get('median',0):,.2f} | {v.get('p90',0):,.2f} | {v.get('mean',0):,.2f} |")
    lines += ['', '## Data availability', '', '| Indicator | Candidate rows | Percent |','|---|---:|---:|']
    for label,n in [('At least one linked closing issue',counts['positive_linkedIssueCount']),('At least one PR comment',counts['positive_commentCount']),('At least one review',counts['positive_reviewCount']),('Nonempty patch',present['patch']),('Nonempty comment array',present['comments']),('Nonempty review array',present['reviews']),('Confirmed complete issue fetch',counts['issue_fetch_complete'])]:
        lines.append(f'| {label} | {n:,} | {pct(n,total):.2f}% |')
    lines += ['', f"Stored linked-issue references: {counts['linked_issue_reference_count']:,}; references with nonempty bodies: {counts['linked_issue_bodies_nonempty']:,}.", '',
              'Minimal search collects counts, labels (up to 25), and closing-issue references (up to 3 per response), but not full discussion/issue bodies. Earlier richer records may coexist. Zero fetched text or patch coverage means not collected, not no discussion or no code changes. Closing-issue links do not cover every informal issue reference.', '',
              '## Collection limitations and interpretation','',
              f'- Collector log contains {len(cap_lines):,} unsplittable search-cap warning occurrences. These are log occurrences, not a count of missing PRs or necessarily unique queries; older collection logs may contain additional caps.',
              '- Only merged PRs returned by keyword searches are included. The corpus is not a random sample of GitHub; it cannot estimate ecosystem-wide adoption or unsuccessful migration rates.',
              '- All input rows parsed successfully. Duplicate checks use case-insensitive repository/PR identity as well as instance IDs. The legacy report uses case-sensitive instance IDs and repository names, so capitalization variants can inflate its unique counts.',
              '- Repository metadata reflects collection-time snapshots; PR histories have unequal observation time. Merge duration is not developer effort.',
              '- Local keyword flags and title categories need manual validation before research conclusions. Do not exclude records merely because they lack linked issues.', '',
              '## Suggested next analysis','',
              'Use audit_sample.csv to inspect all three evidence categories before selecting a research corpus. For a study pilot, deliberately include library and application projects, multiple algorithm families and periods, and manually assessed automation. Preserve ambiguous records and audit exclusions. Fetch patches and contextual issues only after documenting the selection criteria.', '',
              '## Reproduction','',f'Input SHA-256: `{digest.hexdigest()}`','',
              'Run from the repository root:', '', '```bash',
              f'python3 scraper/analysis/profile_candidates.py --in={source} --out-dir={out}', '```', '',
              'Full distributions and coverage are in the accompanying CSVs; summary.json contains metrics and exact heuristic definitions. existing_analytics.json, if present, is the legacy enriched-dataset report: its relevance/test fields are not validated labels for this raw corpus.']
    (out/'report.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps({'rows':total,'repositories':len(repos),'explicit_text_marker':counts['explicit_pqc_text_marker'], 'out':str(out)}), flush=True)


if __name__ == '__main__':
    main()
