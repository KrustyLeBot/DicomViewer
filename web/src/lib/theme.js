const MODALITY_COLORS = {
  DX: '#5b8cff', CR: '#5b8cff', MG: '#5b8cff', XA: '#5b8cff', RF: '#5b8cff',
  CT: '#33c3f0', MR: '#9b7bff', US: '#4fd1c5', NM: '#f78fb3', PT: '#f78fb3',
  SEG: '#2ecc8f', SR: '#ffb454', KO: '#ffb454', SC: '#d16cff', OT: '#d16cff',
  PR: '#ffd166', DOC: '#ffb454',
};

export const modalityColor = (m) => MODALITY_COLORS[(m || '').toUpperCase()] || '#8a93a4';
