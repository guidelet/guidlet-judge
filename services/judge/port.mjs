/** Contract for any judge service. Platform code never owns a compiler. */
export class JudgePort {
  async languages() { throw new Error('JudgePort.languages must be implemented'); }
  async evaluate(_submission, _tests) { throw new Error('JudgePort.evaluate must be implemented'); }
}
