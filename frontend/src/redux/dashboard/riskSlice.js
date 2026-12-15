import { createSlice } from "@reduxjs/toolkit";
import {
  fetchRiskProfile,
  updateRiskProfile,
  fetchFtmoChallenge,
  configureFtmoChallenge,
} from "./riskThunks";

const initialState = {
  profile: null,
  loading: false,
  saving: false,
  error: null,
  saved: false,

  ftmoChallenge: null,
  ftmoChallengeAccountId: null,
  ftmoChallengeLoading: false,
  ftmoChallengeSaving: false,
  ftmoChallengeError: null,
  ftmoChallengeSaved: false,
  ftmoChallengeRequestId: null,
};

const riskSlice = createSlice({
  name: "risk",
  initialState,

  reducers: {
    clearRiskState: (state) => {
      state.error = null;
      state.saved = false;
      state.ftmoChallengeError = null;
      state.ftmoChallengeSaved = false;
    },
  },

  extraReducers: (builder) =>
    builder
      // General risk profile
      .addCase(fetchRiskProfile.pending, (state) => {
        state.loading = true;
        state.error = null;
        state.profile = null;
        state.saved = false;
      })
      .addCase(fetchRiskProfile.fulfilled, (state, action) => {
        state.loading = false;
        state.profile = action.payload;
      })
      .addCase(fetchRiskProfile.rejected, (state, action) => {
        state.loading = false;
        state.profile = null;
        state.error = action.payload;
      })

      .addCase(updateRiskProfile.pending, (state) => {
        state.saving = true;
        state.saved = false;
        state.error = null;
      })
      .addCase(updateRiskProfile.fulfilled, (state, action) => {
        state.saving = false;
        state.saved = true;
        state.profile = action.payload;
      })
      .addCase(updateRiskProfile.rejected, (state, action) => {
        state.saving = false;
        state.error = action.payload;
      })

      // FTMO challenge configuration
      .addCase(fetchFtmoChallenge.pending, (state, action) => {
        state.ftmoChallengeLoading = true;
        state.ftmoChallengeError = null;
        state.ftmoChallengeSaved = false;
        state.ftmoChallenge = null;
        state.ftmoChallengeAccountId = action.meta.arg;
        state.ftmoChallengeRequestId = action.meta.requestId;
      })
      .addCase(fetchFtmoChallenge.fulfilled, (state, action) => {
        if (state.ftmoChallengeRequestId !== action.meta.requestId) {
          return;
        }

        state.ftmoChallengeLoading = false;
        state.ftmoChallenge = action.payload.challenge;
        state.ftmoChallengeAccountId = action.payload.accountId;
        state.ftmoChallengeRequestId = null;
      })
      .addCase(fetchFtmoChallenge.rejected, (state, action) => {
        if (state.ftmoChallengeRequestId !== action.meta.requestId) {
          return;
        }

        state.ftmoChallengeLoading = false;
        state.ftmoChallengeError = action.payload;
        state.ftmoChallengeRequestId = null;
      })

      .addCase(configureFtmoChallenge.pending, (state) => {
        state.ftmoChallengeSaving = true;
        state.ftmoChallengeSaved = false;
        state.ftmoChallengeError = null;
      })
      .addCase(configureFtmoChallenge.fulfilled, (state, action) => {
        state.ftmoChallengeSaving = false;
        state.ftmoChallengeSaved = true;
        state.ftmoChallenge = action.payload.challenge;
        state.ftmoChallengeAccountId = action.payload.accountId;
      })
      .addCase(configureFtmoChallenge.rejected, (state, action) => {
        state.ftmoChallengeSaving = false;
        state.ftmoChallengeError = action.payload;
      }),
});

export const { clearRiskState } = riskSlice.actions;

export default riskSlice.reducer;
