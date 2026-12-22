import { expect, it } from 'vitest'
import { parseSurface } from './surfaceData'
import { parseDesign } from './uiStageVisualUtils'

it('keeps valid steps and actions around malformed design entries', () => {
  const design = parseDesign(JSON.stringify({ cases: [null, { steps: [null, {
    actions: [null, 7, { actionId: 'click' }], expectations: [null, { assertion: 'visible' }],
  }] }] }))
  expect(design?.cases).toMatchObject([{ steps: [{
    actions: [{ actionId: 'click' }], expectations: [{ assertion: 'visible' }],
  }] }])
})

it('skips invalid surface records without dropping valid controls', () => {
  const surface = parseSurface(JSON.stringify({
    pages: [null], controls: [null, { controlId: 'button' }], runtimeVerification: { controls: [null] },
    unknowns: [null], interactions: [null],
  }))
  expect(surface).toMatchObject({ pages: [], controls: [{ controlId: 'button' }], unknowns: [], interactions: [] })
})
