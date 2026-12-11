// MongoDB shape for everything saved about one company. `Mixed` means "any JSON": the figures inside
// each document are flexible, so we do not force a rigid schema on them.
import mongoose from 'mongoose';

const dossierSchema = new mongoose.Schema(
  {
    ticker: { type: String, required: true, unique: true, uppercase: true, trim: true },
    documents: { type: [mongoose.Schema.Types.Mixed], default: [] },
    position: { type: mongoose.Schema.Types.Mixed, default: () => ({ shares: null, avgPrice: null }) },
    notes: { type: [mongoose.Schema.Types.Mixed], default: [] },
  },
  { minimize: false, versionKey: false, timestamps: true },
);

export const Dossier = mongoose.models.Dossier || mongoose.model('Dossier', dossierSchema);
