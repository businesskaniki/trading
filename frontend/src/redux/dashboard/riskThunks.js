import { createAsyncThunk } from "@reduxjs/toolkit";
import riskAPI from "./riskAPI";

const errorMessage = (error, fallback) => {
  const detail = error.response?.data?.detail;

  if (Array.isArray(detail)) {
    return detail.map((item) => item.msg).join(" ");
  }

  return detail || error.message || fallback;
};

export const fetchRiskProfile = createAsyncThunk(
  "risk/fetchProfile",
  async (accountId, thunkAPI) => {
    try {
      return await riskAPI.getProfile(accountId);
    } catch (error) {
      return thunkAPI.rejectWithValue(
        errorMessage(error, "Failed to fetch risk profile."),
      );
    }
  },
);

export const updateRiskProfile = createAsyncThunk(
  "risk/updateProfile",
  async ({ accountId, data }, thunkAPI) => {
    try {
      return await riskAPI.updateProfile(accountId, data);
    } catch (error) {
      return thunkAPI.rejectWithValue(
        errorMessage(error, "Failed to update risk profile."),
      );
    }
  },
);

export const fetchFtmoChallenge = createAsyncThunk(
  "risk/fetchFtmoChallenge",
  async (accountId, thunkAPI) => {
    try {
      const challenge = await riskAPI.getFtmoChallenge(accountId);

      return {
        accountId,
        challenge,
      };
    } catch (error) {
      return thunkAPI.rejectWithValue(
        errorMessage(error, "Failed to fetch FTMO challenge configuration."),
      );
    }
  },
);

export const configureFtmoChallenge = createAsyncThunk(
  "risk/configureFtmoChallenge",
  async ({ accountId, data }, thunkAPI) => {
    try {
      const challenge = await riskAPI.configureFtmoChallenge(accountId, data);

      return {
        accountId,
        challenge,
      };
    } catch (error) {
      return thunkAPI.rejectWithValue(
        errorMessage(error, "Failed to configure FTMO challenge."),
      );
    }
  },
);
