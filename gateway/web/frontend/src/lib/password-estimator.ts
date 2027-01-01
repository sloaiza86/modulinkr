import { ZxcvbnFactory } from '@zxcvbn-ts/core'
import { adjacencyGraphs, dictionary } from '@zxcvbn-ts/language-common'

const estimator = new ZxcvbnFactory({ graphs: adjacencyGraphs, dictionary, maxLength: 100 })

export function estimateStrength(value: string) {
  // La evaluación es local y orientativa. Solo el validador de la cuenta decide si se admite.
  const { score } = estimator.check(value, ['ModuLinkr'])
  return Math.max(1, score)
}
