import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

import {
  precheckAdversarialAxis,
  runAdversarialAxis,
  runNeutralAxis,
  toGroupFindings,
} from '../scripts/pr-review-codex-set.mjs'

const makeTarget = (root) => ({
  target_identity: 'gitlab:gitlab.com/moxa/sw/maf/app#12',
  platform: 'gitlab',
  host: 'gitlab.com',
  destination_repo: 'moxa/sw/maf/app',
  source_repo: 'moxa/sw/maf/app',
  review_root: root,
  head: 'a'.repeat(40),
  head_ref: 'feat/x',
  base: 'b'.repeat(40),
  base_ref: 'main',
  authored_diff_base: 'b'.repeat(40),
  changed_files: ['src/index.ts'],
})

test('runNeutralAxis passes isolation flags and parses JSONL findings', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'codex-neutral-'))
  try {
    let capturedCall = null
    const res = await runNeutralAxis({
      targets: [makeTarget(dir)],
      runRoot: dir,
      model: 'gpt-6.2-sol',
      effort: 'high',
      diffLoader: () => 'diff --git a/src/index.ts b/src/index.ts\n+const x = 1\n',
      executor: async (call) => {
        capturedCall = call
        return {
          status: 'completed',
          finalOutput: JSON.stringify({
            findings: [{
              title: '[P1] Missing check',
              body: 'Validate input',
              priority: 'P1',
              code_location: {
                absolute_file_path: `${dir}/src/index.ts`,
                line_range: { start: 1, end: 1 },
              },
            }],
          }),
        }
      },
    })
    assert.equal(res.status, 'OK')
    assert.ok(capturedCall.argv.includes('features.memories=false'))
    assert.ok(capturedCall.argv.includes('features.hooks=false'))
    assert.ok(capturedCall.argv.includes('mcp_servers={}'))
    assert.equal(res.findings.length, 1)
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})

test('precheckAdversarialAxis and runAdversarialAxis work standalone without pluginDir', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'codex-adv-'))
  try {
    const target = makeTarget(dir)
    const pre = await precheckAdversarialAxis({
      targets: [target],
      diffLoader: () => 'diff --git a/src/index.ts b/src/index.ts\n+return null\n',
    })
    assert.equal(pre.status, 'READY')
    assert.ok(pre.prompt_chars > 0)

    let capturedOptions = null
    const res = await runAdversarialAxis({
      targets: [target],
      model: 'gpt-6.2-sol',
      effort: 'xhigh',
      cwd: dir,
      diffLoader: () => 'diff --git a/src/index.ts b/src/index.ts\n+return null\n',
      executor: async (_workdir, options) => {
        capturedOptions = options
        return {
          status: 0,
          finalMessage: JSON.stringify({
            findings: [{
              target_identity: target.target_identity,
              severity: 'HIGH',
              file: `${dir}/src/index.ts`,
              line_start: 1,
              line_end: 1,
              title: 'Null return unhandled',
              body: 'Caller dereferences null',
              confidence: 0.9,
              anchor: 'return null',
            }],
          }),
        }
      },
    })
    assert.equal(res.status, 'OK')
    assert.ok(capturedOptions.schemaPath.endsWith('review-findings-schema.json'))
    const grouped = toGroupFindings({
      findings: res.findings,
      targets: [target],
      source: 'codex-adversarial',
      reportedModel: 'gpt-6.2-sol',
    })
    assert.equal(grouped.findings.length, 1)
    assert.equal(grouped.findings[0].file, 'src/index.ts')
    assert.equal(grouped.findings[0].tag, '[Codex-adversarial]')
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})
