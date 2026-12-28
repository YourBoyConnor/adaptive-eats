from fastapi import FastAPI, HTTPException, Request
from fastapi import UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
import warnings
import openai
import os
import base64
from typing import List
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

# Suppress the Pydantic V1 compatibility warning
warnings.filterwarnings("ignore", message="Core Pydantic V1 functionality isn't compatible with Python 3.14 or greater.")

app = FastAPI(title="AdaptiveEats", description="AI-powered recipe adaptation for dietary restrictions")

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "https://adaptive-eats.vercel.app",
        "https://adaptive-eats-frontend.vercel.app",
        "https://www.adaptive-eats.com",
        "https://adaptive-eats.com",
    ],
    allow_origin_regex=r"https://adaptive-eats-[a-z0-9-]+-yourboyconnors-projects\.vercel\.app",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Initialize OpenAI (you'll need to set OPENAI_API_KEY environment variable)
client = openai.OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

def client_ip(request: Request) -> str:
    return request.headers.get("x-real-ip") or request.client.host

limiter = Limiter(key_func=client_ip)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

MAX_IMAGE_BYTES = 5 * 1024 * 1024

class RecipeRequest(BaseModel):
    recipe_text: str
    dietary_restrictions: List[str] = []
    allergies: List[str] = []

class RecipeResponse(BaseModel):
    original_recipe: str
    adapted_recipe: str
    dietary_restrictions: List[str]
    allergies: List[str]
    substitutions_made: List[str]
    nutrition_facts: List[str] = []

class AIRecipe(BaseModel):
    title: str
    ingredients: List[str]
    instructions: List[str]
    notes: List[str]
    substitutions: List[str]
    nutrition: List[str]

FORMAT_RULES = (
    "Adapt ONLY for the restrictions and allergens the user listed. "
    "Give one definite choice per ingredient, with no 'or' alternatives. "
    "Name the exact type of every oil, butter, milk, flour and sauce, and make "
    "sure each one is safe for the user's allergens. "
    "Never add a common allergen (peanuts, tree nuts, milk, eggs, wheat, soy, "
    "fish, shellfish, sesame) that the original or standard recipe doesn't contain. "
    "Substitutions must look like '<original> -> <replacement>', and list only "
    "swaps actually used in the ingredients. If there are none, return an empty list. "
    "The last note must start with 'Contains:' and list every common allergen in "
    "the finished recipe, including those hidden in ingredients such as mayonnaise "
    "(eggs), soy sauce (soy, wheat) and bread (wheat). "
    "Nutrition is per serving, one entry each, like 'Calories: 350 kcal', for: "
    "Calories, Protein, Carbs, Fat, Fiber, Sugar, Sodium, Servings. "
    "Do not number the instructions."
)

def ask_ai(model: str, messages: list) -> tuple[str, List[str], List[str]]:
    try:
        response = client.chat.completions.parse(
            model=model,
            messages=messages,
            response_format=AIRecipe,
            max_tokens=2000,
            temperature=0.2,
        )
        recipe = response.choices[0].message.parsed
        if recipe is None:
            raise ValueError("model returned no recipe")
    except Exception as e:
        print(f"AI error: {e}")
        raise HTTPException(502, "Recipe service unavailable, try again later")

    lines = [f"Title: {recipe.title}", "", "Ingredients:"]
    lines += [f"- {i}" for i in recipe.ingredients]
    lines += ["", "Instructions:"]
    lines += [f"{n}. {step}" for n, step in enumerate(recipe.instructions, 1)]
    if recipe.notes:
        lines += ["", "Notes:"] + [f"- {n}" for n in recipe.notes]
    return "\n".join(lines), recipe.substitutions, recipe.nutrition

def adapt_recipe_with_ai(recipe_text: str, dietary_restrictions: List[str], allergies: List[str]) -> tuple[str, List[str], List[str]]:
    """
    Use OpenAI to adapt a recipe for a specific dietary restriction
    """
    if not dietary_restrictions and not allergies:
        restriction_text = "with no dietary restrictions or allergies."
    elif dietary_restrictions and allergies:
        restriction_text = f"that is {', '.join(dietary_restrictions)} and avoiding these allergens: {', '.join(allergies)}."
    elif dietary_restrictions:
        restriction_text = f"that is {', '.join(dietary_restrictions)}."
    elif allergies:
        restriction_text = f"avoiding these allergens: {', '.join(allergies)}."
    else:
        restriction_text = "with no dietary restrictions or allergies."

    prompt = f"""
    Adapt the following recipe {restriction_text}
    
    Requirements:
    1. Replace any non-compliant ingredients with suitable alternatives
    2. Adjust cooking instructions if needed
    3. Maintain the same general structure and cooking method
    4. Ensure the adapted recipe is delicious and practical
    
    Original Recipe:
    {recipe_text}
    
    {FORMAT_RULES}
    """

    return ask_ai(
        os.getenv("TEXT_MODEL", "gpt-4o-mini"),
        [{"role": "user", "content": prompt}],
    )

def generate_recipe_from_image_with_ai(image_data_url: str, dietary_restrictions: List[str], allergies: List[str]) -> tuple[str, List[str], List[str]]:
    """
    Use OpenAI Vision to recognize the dish from an image and produce a suitable recipe
    adapted for the specified dietary restriction ('no-restrictions' for general recipe).
    """
    if not dietary_restrictions and not allergies:
        dietary_instruction = (
            "Create a high-quality, practical recipe (ingredients + step-by-step instructions)."
        )
    elif dietary_restrictions and allergies:
        dietary_instruction = (
            f"Create a high-quality, practical recipe (ingredients + step-by-step instructions) that is {', '.join(dietary_restrictions)} and strictly avoids these allergens: {', '.join(allergies)}. "
            "Propose safe substitutions where needed and clearly avoid cross-contamination risks."
        )
    elif dietary_restrictions:
        dietary_instruction = (
            f"Create a high-quality, practical recipe (ingredients + step-by-step instructions) that is {', '.join(dietary_restrictions)}. "
            "If the recognized dish is incompatible, propose a similar dish that fits the restriction."
        )
    elif allergies:
        dietary_instruction = (
            f"Create a high-quality, practical recipe (ingredients + step-by-step instructions) that strictly avoids these allergens: {', '.join(allergies)}. "
            "Propose safe substitutions where needed and clearly avoid cross-contamination risks."
        )
    else:
        dietary_instruction = (
            "Create a high-quality, practical recipe (ingredients + step-by-step instructions)."
        )

    system_text = (
        "You are a culinary expert. Recognize the food in the image, then write a professional-level recipe. "
        "Be concise but complete. Use common household measurements."
    )

    user_text = (
        "Analyze the image to identify the dish and its main ingredients. "
        f"Then: {dietary_instruction}\n\n"
        "IMPORTANT: Infer the canonical, widely-accepted standard recipe for the recognized dish with NO dietary restrictions (the 'baseline').\n"
        "List substitutions by comparing the adapted recipe you produce to that baseline.\n"
        "Substitutions MUST be in the form '<baseline ingredient> -> <adapted ingredient>'.\n"
        "Example: 'Beef tenderloin -> Portobello mushroom' (not 'Portobello -> zucchini').\n\n"
        f"{FORMAT_RULES}"
    )

    return ask_ai(
        os.getenv("VISION_MODEL", "gpt-4o-mini"),
        [
            {"role": "system", "content": system_text},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {"type": "image_url", "image_url": {"url": image_data_url}},
                ],
            },
        ],
    )
    
@app.get("/health")
async def health_check():
    return {"status": "healthy", "message": "AdaptiveEats API is running"}

@app.post("/adapt-recipe", response_model=RecipeResponse)
@limiter.limit("10/minute")
def adapt_recipe(request: Request, body: RecipeRequest):
    if not body.dietary_restrictions and not body.allergies:
        adapted_recipe, substitutions, nutrition = body.recipe_text, [], []
    else:
        adapted_recipe, substitutions, nutrition = adapt_recipe_with_ai(
            body.recipe_text, body.dietary_restrictions, body.allergies
        )
    return RecipeResponse(
        original_recipe=body.recipe_text,
        adapted_recipe=adapted_recipe,
        dietary_restrictions=body.dietary_restrictions,
        allergies=body.allergies,
        substitutions_made=substitutions,
        nutrition_facts=nutrition,
    )

@app.post("/adapt-from-image", response_model=RecipeResponse)
@limiter.limit("10/minute")
async def adapt_from_image(
    request: Request,
    file: UploadFile = File(...),
    dietary_restrictions: List[str] = Form([]),
    allergies: List[str] = Form([]),
):
    if not (file.content_type or "").startswith("image/"):
        raise HTTPException(415, "Please upload an image")
    content = await file.read(MAX_IMAGE_BYTES + 1)
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "Image must be under 5 MB")

    b64 = base64.b64encode(content).decode("utf-8")
    adapted_recipe, substitutions, nutrition = await run_in_threadpool(
        generate_recipe_from_image_with_ai,
        f"data:{file.content_type};base64,{b64}",
        dietary_restrictions,
        allergies,
    )
    return RecipeResponse(
        original_recipe="",
        adapted_recipe=adapted_recipe,
        dietary_restrictions=dietary_restrictions,
        allergies=allergies,
        substitutions_made=substitutions,
        nutrition_facts=nutrition,
    )

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
