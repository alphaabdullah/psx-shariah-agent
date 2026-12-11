// MongoDB shape for the imported Shariah list. There is only ever one: the latest notice (_id 'latest').
import mongoose from 'mongoose';

const kmiListSchema = new mongoose.Schema(
  {
    _id: { type: String, default: 'latest' },
    meta: { type: mongoose.Schema.Types.Mixed, default: {} },
    rows: { type: [mongoose.Schema.Types.Mixed], default: [] },
    kmi30: { type: [String], default: [] },
    savedAt: { type: String, default: () => new Date().toISOString() },
  },
  { minimize: false, versionKey: false },
);

export const KmiList = mongoose.models.KmiList || mongoose.model('KmiList', kmiListSchema);
