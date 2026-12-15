import api from "../../api/axios";

const riskAPI = {
  // General account risk profile
  getProfile: async (accountId) =>
    (await api.get(`/risk/accounts/${accountId}`)).data,

  updateProfile: async (accountId, data) =>
    (await api.patch(`/risk/accounts/${accountId}`, data)).data,

  // FTMO challenge configuration
  getFtmoChallenge: async (accountId) =>
    (await api.get(`/ftmo/accounts/${accountId}/challenge`)).data,

  configureFtmoChallenge: async (accountId, data) =>
    (await api.post(`/ftmo/accounts/${accountId}/challenge`, data)).data,
};

export default riskAPI;
