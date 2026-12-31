import { defineEventHandler, getRouterParam } from "h3"
import { noStore, toHttpError } from "~~/server/utils/operator/http"
import { mutateAgentLifecycle } from "~~/server/utils/operator/mutation"

export default defineEventHandler(async (event) => {
  noStore(event)
  try {
    return await mutateAgentLifecycle(event, getRouterParam(event, "agentId"), "activate")
  } catch (error) {
    toHttpError(error)
  }
})
