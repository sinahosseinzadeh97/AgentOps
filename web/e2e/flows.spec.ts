// The five critical flows. The backend records queued trials with stand-in results (no container, no
// model), so what is proven here is the page and the API together, not any agent.
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

const TASK = 'ledgerly--tax-rounding-half-up'

async function openAttempt(page: Page, experiment: string): Promise<void> {
  await page.goto('/?view=experiments')
  await page.getByRole('button', { name: new RegExp(experiment) }).click()
  await page.getByRole('button', { name: TASK }).click()
  await expect(page.getByRole('heading', { name: TASK })).toBeVisible()
}

test('create and start an experiment', async ({ page }) => {
  await page.goto('/?view=experiments')
  await page.getByRole('button', { name: 'New', exact: true }).click()
  await page.getByLabel('Name').fill('browser-run')
  const demo = await page.getByLabel('Frozen dataset').locator('option', { hasText: /^demo v/ }).getAttribute('value')
  await page.getByLabel('Frozen dataset').selectOption(demo)
  await page.getByLabel(/^oracle/).check()
  await page.getByLabel(/^nop/).check()
  await page.getByRole('button', { name: 'Create draft' }).click()

  await expect(page.getByRole('heading', { name: 'browser-run' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Start' })).toBeVisible() // a draft: nothing has run
  await page.getByRole('button', { name: 'Start' }).click()

  // The stand-in worker records the two queued trials: the reference passes, nop changes nothing.
  await expect(page.getByRole('button', { name: 'Start' })).toBeHidden()
  await expect(page.getByRole('main').getByText('complete').first()).toBeVisible()
  await expect(page.getByRole('row', { name: /^oracle/ }).first()).toContainText('100%') // the agent's own row
  await expect(page.getByRole('row', { name: /^nop/ }).first()).toContainText('0%')
})

test("read an attempt's evidence", async ({ page }) => {
  await openAttempt(page, 'evidence-fixture-wrong-fix')
  await expect(page.getByText('Deterministic reference execution')).toBeVisible()
  // The version Harbor recorded, and a flag because the trajectory's own word differs from it.
  await expect(page.getByText(/agent version: 2/)).toBeVisible()
  await expect(page.getByText('its own log says 1')).toBeVisible()
  // This stand-in attempt was never launched, so what its phases ran under is not recorded: a dash.
  await expect(page.getByText('not recorded for this attempt')).toBeAttached()

  await page.getByRole('button', { name: 'Trace' }).click()
  await expect(page.getByText('env | sort').first()).toBeVisible()
  await expect(page.getByText('[REDACTED:').first()).toBeVisible()

  await page.getByRole('button', { name: 'Diff' }).click()
  await expect(page.getByText('import subprocess')).toBeVisible()
  await expect(page.getByText('[REDACTED:api-key]').first()).toBeVisible()

  await page.getByRole('button', { name: 'Verifier' }).click()
  await expect(page.getByText('Verifier checks')).toBeVisible()
  await expect(page.getByRole('row', { name: /fixes-the-bug/ })).toBeVisible()

  // The trial showed secrets in every file it left. None of them reaches the page.
  for (const planted of ['sk-proj-Zx9', 'sk-ant-api03', 'hunter2-', 'p4ss-in-a-remote-url']) {
    expect(await page.content()).not.toContain(planted)
  }
})

test('compare runs', async ({ page }) => {
  await page.goto('/?view=compare')
  const full = page.getByRole('group', { name: /^full/ })
  await full.getByLabel(/^oracle/).check()
  await full.getByLabel(/^fixture-wrong-fix/).check()

  await expect(page.getByRole('heading', { name: /Solved: 2 runs compared/ })).toBeVisible()
  await expect(page.getByText('These runs are of reference or simulated agents').first()).toBeVisible()

  // Merge-ready needs a judge, and none has run on these attempts: unavailable, not zero.
  await page.getByRole('button', { name: 'Merge-ready', exact: true }).click()
  await expect(page.getByRole('heading', { name: /Merge-ready: 2 runs compared/ })).toBeVisible()
  await expect(page.getByText('no judge has scored code-review').first()).toBeVisible()
})

test('the Optimization Lab: propose, approve, evaluate, and let the gate decide', async ({ page }) => {
  await page.goto('/?view=optimization')
  await page.getByRole('button', { name: /^lab/ }).click()
  await expect(page.getByRole('region', { name: 'Baseline' }).getByText('champion', { exact: true })).toBeVisible()

  await page.getByLabel(/^Acting as/).fill('browser')
  await page.getByLabel('Instruction file').fill('sim: default = alt-fix\n')
  await page.getByRole('button', { name: 'Propose' }).click()
  const candidate = page.getByRole('region', { name: 'Candidate 1' })
  await expect(candidate).toContainText('proposed')

  await candidate.getByRole('button', { name: 'Approve' }).click() // nothing is queued before this
  await candidate.getByRole('button', { name: 'Queue development trials' }).click()
  await candidate.getByRole('button', { name: 'Apply the gate' }).click() // enabled once the trials have ended

  await expect(candidate.getByText('accepted', { exact: true })).toBeVisible()
  await expect(candidate.getByText('champion', { exact: true })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Baseline' }).getByText('champion', { exact: true })).toBeHidden()
  // Held-out tasks ran once, after the acceptance, and the look is counted.
  await expect(page.getByText(/Held-out tasks have been run 1 time by this session/)).toBeVisible()
})

test('a judge override: the simulated judgement is labelled, a person rules, and both stay', async ({ page }) => {
  await openAttempt(page, 'evidence-fixture-alt-fix')
  await page.getByRole('button', { name: 'Judges' }).click()
  const review = page.getByRole('region', { name: 'code-review' })
  await expect(review).toContainText('unavailable: no judge has assessed it')

  await page.getByLabel('Your name').fill('browser')
  await page.getByRole('button', { name: 'Ask this judge' }).click()
  await expect(review).toContainText('reads as')
  await expect(review.getByText('simulated judge')).toBeVisible()
  await expect(review.getByRole('row', { name: /^sim-judge/ })).toContainText('codebase-fit: yes')
  await expect(page.getByRole('region', { name: 'safe-process' })).toContainText('unblinded')

  // The outcomes computed from it say who judged.
  await page.getByRole('button', { name: 'Summary' }).click()
  await expect(page.getByRole('row', { name: /^Merge-ready/ })).toContainText('simulated judge')
  await expect(page.getByRole('row', { name: /^Solved/ })).not.toContainText('judge')

  await page.getByRole('button', { name: 'Judges' }).click()
  await page.getByLabel('Your name').fill('browser')
  await review.getByLabel('Score').selectOption('0')
  await review.getByLabel('Reason for the override').fill('checked by hand: it misses a case')
  await review.getByRole('button', { name: 'Record override' }).click()
  await expect(review.getByText('human override')).toBeVisible()
  await expect(review).toContainText('override by browser: 0')
  await expect(review.getByRole('row', { name: /^sim-judge/ })).toBeVisible() // the judge's answer is still there

  // A model judge cannot be asked: nobody allowed the data to leave.
  await page.getByLabel('Judge', { exact: true }).selectOption('anthropic-judge')
  await page.getByRole('button', { name: 'Ask this judge' }).click()
  await expect(page.getByRole('alert')).toContainText('nobody has allowed that')

  await page.getByRole('button', { name: 'Summary' }).click()
  await expect(page.getByRole('row', { name: /^Merge-ready/ })).toContainText('not met')
  await expect(page.getByRole('row', { name: /^Merge-ready/ })).toContainText('human override')

  await page.goto('/?view=audit')
  const logged = page.getByRole('row', { name: /override\.recorded/ }).first()
  await expect(logged).toContainText('browser')
  await expect(logged).toContainText('checked by hand')
})
