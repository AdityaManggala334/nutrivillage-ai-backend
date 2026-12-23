"""Model ORM. Impor di sini agar `Base.metadata` mengenali semua tabel."""

from app.models.beneficiary_group import BeneficiaryGroup, BeneficiaryLevel
from app.models.budget_policy import BudgetPolicy
from app.models.catalog import (
    Ingredient,
    IngredientAllergen,
    LocalAvailability,
    LocalProductionHistory,
    LocalProductionRecord,
    NutritionFact,
    NutritionVariant,
    Region,
    SeasonalAvailability,
)
from app.models.content import Article, FoodSafetyInfo, Notification
from app.models.family import FamilyMember, FamilyProfile
from app.models.history import HistoryEntry
from app.models.planning import (
    Favorite,
    LlmExplanation,
    MealPlan,
    Recommendation,
    RecommendationItem,
    ShoppingList,
    ShoppingListItem,
    SystemConfig,
)
from app.models.market import (
    MarketMenu,
    MarketPriceObservation,
    MarketPriceStatusHistory,
    MarketVendor,
)
from app.models.price import (
    Price,
    PriceHistory,
    PriceVerification,
    ScrapedPrice,
    ScraperRun,
)
from app.models.recipe import Recipe, RecipeIngredient, RecipeNutrition
from app.models.session import RefreshToken
from app.models.standard import AnthropometryStandard, NutritionStandard
from app.models.school import School
from app.models.sppg import SppgOfficer
from app.models.user import User, UserRole

__all__ = [
    # Auth & SPPG
    "User",
    "UserRole",
    "RefreshToken",
    "SppgOfficer",
    "School",
    "BeneficiaryGroup",
    "BeneficiaryLevel",
    "BudgetPolicy",
    # Wilayah & bahan
    "Region",
    "Ingredient",
    "IngredientAllergen",
    "NutritionFact",
    "NutritionVariant",
    "SeasonalAvailability",
    "LocalAvailability",
    "LocalProductionRecord",
    "LocalProductionHistory",
    # Harga
    "Price",
    "PriceVerification",
    "PriceHistory",
    "ScrapedPrice",
    "ScraperRun",
    # Harga makanan siap santap (domain terpisah)
    "MarketVendor",
    "MarketMenu",
    "MarketPriceObservation",
    "MarketPriceStatusHistory",
    # Resep
    "Recipe",
    "RecipeNutrition",
    "RecipeIngredient",
    # Keluarga
    "FamilyProfile",
    "FamilyMember",
    # Riwayat
    "HistoryEntry",
    # Rekomendasi, planner, belanja
    "Recommendation",
    "RecommendationItem",
    "LlmExplanation",
    "MealPlan",
    "ShoppingList",
    "ShoppingListItem",
    "Favorite",
    "SystemConfig",
    # Konten
    "Article",
    "Notification",
    "FoodSafetyInfo",
    # Acuan gizi nasional
    "NutritionStandard",
    "AnthropometryStandard",
]

from app.models.final_dataset import (  # noqa: E402,F401
    AllergenFinalEvidence, DatasetImportBatch, FinalIngredientAttributes,
    IngredientIdMap, NutritionAttributeStatus, RecipeIdMap, SeasonalEvidence,
)
