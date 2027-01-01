/* The dispatch Loading Instruction uses loaded weight, or the stored weight on older manifests. */
const loadPlannerWeights = {
  loaded(position) {
    return position.loaded_weight_lbs ?? position.weight_lbs;
  },
  tare(position) {
    return position.loaded_weight_lbs == null ? 0 : Number(position.tare_lbs ?? 0);
  },
  breakdown(positions, pounds) {
    let freight = 0, tare = 0;
    for (const position of positions) {
      freight += Number(position.weight_lbs);
      tare += this.tare(position);
    }
    return tare ? `${pounds(freight)} net freight · ${pounds(tare)} ULD tare` : 'Includes ULD tare where recorded';
  },
  tareLabel(position, pounds) {
    const tare = this.tare(position);
    return tare ? `<span class="unit">Incl. ${pounds(tare)} tare</span>` : '';
  },
};

if (typeof module !== 'undefined') module.exports = loadPlannerWeights;
