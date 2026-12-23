import i18n from "i18next";
import LanguageDetector from "i18next-browser-languagedetector";
import { initReactI18next } from "react-i18next";

import frCommon from "@/i18n/fr/common.json";
import frAuth from "@/i18n/fr/auth.json";
import frNav from "@/i18n/fr/nav.json";
import frWorkspaces from "@/i18n/fr/workspaces.json";
import frWorkspace from "@/i18n/fr/workspace.json";
import frHarpocrate from "@/i18n/fr/harpocrate.json";
import frModels from "@/i18n/fr/models.json";
import frOidc from "@/i18n/fr/oidc.json";
import frLogin from "@/i18n/fr/login.json";
import frPlayground from "@/i18n/fr/playground.json";
import frPrompts from "@/i18n/fr/prompts.json";
import frTriggers from "@/i18n/fr/triggers.json";
import frApikeys from "@/i18n/fr/apikeys.json";
import frGitWebhooks from "@/i18n/fr/git_webhooks.json";
import frPush from "@/i18n/fr/push.json";
import frMcp from "@/i18n/fr/mcp.json";
import frChunkingStrategies from "@/i18n/fr/chunking_strategies.json";
import frEventsProducer from "@/i18n/fr/events_producer.json";
import frIntegration from "@/i18n/fr/integration.json";
import frProfile from "@/i18n/fr/profile.json";
import frProcessing from "@/i18n/fr/processing.json";
import frExtraction from "@/i18n/fr/extraction.json";
import frUsers from "@/i18n/fr/users.json";

import enCommon from "@/i18n/en/common.json";
import enAuth from "@/i18n/en/auth.json";
import enNav from "@/i18n/en/nav.json";
import enWorkspaces from "@/i18n/en/workspaces.json";
import enWorkspace from "@/i18n/en/workspace.json";
import enHarpocrate from "@/i18n/en/harpocrate.json";
import enModels from "@/i18n/en/models.json";
import enOidc from "@/i18n/en/oidc.json";
import enLogin from "@/i18n/en/login.json";
import enPlayground from "@/i18n/en/playground.json";
import enPrompts from "@/i18n/en/prompts.json";
import enTriggers from "@/i18n/en/triggers.json";
import enApikeys from "@/i18n/en/apikeys.json";
import enGitWebhooks from "@/i18n/en/git_webhooks.json";
import enPush from "@/i18n/en/push.json";
import enMcp from "@/i18n/en/mcp.json";
import enChunkingStrategies from "@/i18n/en/chunking_strategies.json";
import enEventsProducer from "@/i18n/en/events_producer.json";
import enIntegration from "@/i18n/en/integration.json";
import enProfile from "@/i18n/en/profile.json";
import enProcessing from "@/i18n/en/processing.json";
import enExtraction from "@/i18n/en/extraction.json";
import enUsers from "@/i18n/en/users.json";

void i18n
  .use(LanguageDetector)
  .use(initReactI18next)
  .init({
    fallbackLng: "fr",
    supportedLngs: ["fr", "en"],
    ns: [
      "common",
      "auth",
      "nav",
      "workspaces",
      "workspace",
      "harpocrate",
      "models",
      "oidc",
      "login",
      "playground",
      "prompts",
      "triggers",
      "apikeys",
      "git_webhooks",
      "chunking_strategies",
      "events_producer",
      "integration",
      "push",
      "mcp",
      "profile",
      "processing",
      "extraction",
      "users",
    ],
    defaultNS: "common",
    resources: {
      fr: {
        common: frCommon,
        auth: frAuth,
        nav: frNav,
        workspaces: frWorkspaces,
        workspace: frWorkspace,
        harpocrate: frHarpocrate,
        models: frModels,
        oidc: frOidc,
        login: frLogin,
        playground: frPlayground,
        prompts: frPrompts,
        triggers: frTriggers,
        apikeys: frApikeys,
        git_webhooks: frGitWebhooks,
        chunking_strategies: frChunkingStrategies,
        events_producer: frEventsProducer,
        integration: frIntegration,
        push: frPush,
        mcp: frMcp,
        profile: frProfile,
        processing: frProcessing,
        extraction: frExtraction,
        users: frUsers,
      },
      en: {
        common: enCommon,
        auth: enAuth,
        nav: enNav,
        workspaces: enWorkspaces,
        workspace: enWorkspace,
        harpocrate: enHarpocrate,
        models: enModels,
        oidc: enOidc,
        login: enLogin,
        playground: enPlayground,
        prompts: enPrompts,
        triggers: enTriggers,
        apikeys: enApikeys,
        git_webhooks: enGitWebhooks,
        chunking_strategies: enChunkingStrategies,
        events_producer: enEventsProducer,
        integration: enIntegration,
        push: enPush,
        mcp: enMcp,
        profile: enProfile,
        processing: enProcessing,
        extraction: enExtraction,
        users: enUsers,
      },
    },
    interpolation: { escapeValue: false },
  });

export default i18n;
