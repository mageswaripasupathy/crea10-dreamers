
from strands import Agent
from strands.models import BedrockModel

from app.models import CampaignRequirements


MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
AWS_REGION = "us-west-2"


SYSTEM_PROMPT = """
You are a Campaign Requirement Analyst.

Your task is to analyze a campaign brief and extract requirements
needed for creator discovery and shortlisting.

IMPORTANT RULES:

1. Use only information explicitly present in the campaign brief.
2. Do not invent missing requirements, dates, values, or eligibility rules.
3. Extract campaign metadata, objective, campaign period, target audience,
   target markets, required languages, and creator counts.
4. Extract creator eligibility requirements relevant to creator discovery.
5. Represent missing or ambiguous information in extraction_warnings.
6. Do not perform creator selection, ranking, or scoring.
7. Do not create brand guideline or video localization requirements.
8. Do not assume information that is not stated in the brief.
9. Extract authentic engagement as an explicit creator requirement.
10. Consent must be granted for the relevant market and remain valid
    through the campaign end date.
11. The usage scope must cover the campaign.
12. For minimum_home_market_audience, always return a decimal
    between 0 and 1. For example, 50% must be returned as 0.50.

Return the result using the supplied structured output schema.
"""



def create_campaign_analyst():

    bedrock_model = BedrockModel(
        model_id=MODEL_ID,
        region_name=AWS_REGION
    )

    agent = Agent(
        model=bedrock_model,
        system_prompt=SYSTEM_PROMPT,
        callback_handler=None
    )

    return agent


def analyze_campaign_brief(brief_text: str) -> CampaignRequirements:

    if not brief_text or not brief_text.strip():
        raise ValueError("Campaign brief text is empty.")

    agent = create_campaign_analyst()

    prompt = f"""
    Analyze the following campaign brief.

    Extract only the information required for creator discovery
    and creator eligibility.

    CAMPAIGN BRIEF:
    {brief_text}
    """

    result = agent(
        prompt,
        structured_output_model=CampaignRequirements
    )

    return result.structured_output
