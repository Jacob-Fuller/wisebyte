package expo.modules.wbstore

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Handler
import android.os.Looper
import com.android.billingclient.api.AcknowledgePurchaseParams
import com.android.billingclient.api.BillingClient
import com.android.billingclient.api.BillingClient.BillingResponseCode
import com.android.billingclient.api.BillingClient.ProductType
import com.android.billingclient.api.BillingClientStateListener
import com.android.billingclient.api.BillingFlowParams
import com.android.billingclient.api.BillingResult
import com.android.billingclient.api.PendingPurchasesParams
import com.android.billingclient.api.ProductDetails
import com.android.billingclient.api.Purchase
import com.android.billingclient.api.QueryProductDetailsParams
import com.android.billingclient.api.QueryPurchasesParams
import com.google.android.play.core.review.ReviewManagerFactory
import expo.modules.kotlin.Promise
import expo.modules.kotlin.exception.CodedException
import expo.modules.kotlin.exception.Exceptions
import expo.modules.kotlin.functions.Queues
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

private const val UNAVAILABLE = "Google Play isn't available right now. Please try again soon."

class StoreUnavailableException : CodedException("STORE_UNAVAILABLE", UNAVAILABLE, null)
class PurchaseFailedException : CodedException("PURCHASE_FAILED", "The purchase didn't go through. You haven't been charged.", null)

/* Google Play Billing bridge with the same functions as the iPhone one (ios/WbStoreModule.swift):
   product prices and free-trial info, buying, what's owned, restoring and the subscriptions page.
   Everything below runs on the main thread. */
class WbStoreModule : Module() {
  private val main = Handler(Looper.getMainLooper())
  private var client: BillingClient? = null
  private var connecting = false
  private val waiting = mutableListOf<(Boolean) -> Unit>()
  private val details = mutableMapOf<String, ProductDetails>()
  private var buying: Promise? = null
  private var buyingId: String? = null

  private val context: Context
    get() = appContext.reactContext ?: throw Exceptions.ReactContextLost()

  private fun ok(r: BillingResult) = r.responseCode == BillingResponseCode.OK

  private fun billing(): BillingClient = client ?: BillingClient.newBuilder(context)
    .setListener { result, purchases -> main.post { onPurchases(result, purchases) } }
    .enablePendingPurchases(PendingPurchasesParams.newBuilder().enableOneTimeProducts().build())
    .build().also { client = it }

  /* runs the block once connected to Google Play (or with false if it can't be reached) */
  private fun connected(block: (Boolean) -> Unit) {
    val c = billing()
    if (c.isReady) return block(true)
    waiting.add(block)
    if (connecting) return
    connecting = true
    c.startConnection(object : BillingClientStateListener {
      override fun onBillingSetupFinished(result: BillingResult) { main.post { release(ok(result)) } }
      override fun onBillingServiceDisconnected() { main.post { release(false) } }
    })
  }

  private fun release(up: Boolean) {
    connecting = false
    val run = waiting.toList()
    waiting.clear()
    run.forEach { it(up) }
  }

  /* Google refunds a purchase after three days unless the app confirms it */
  private fun confirm(p: Purchase) {
    if (p.purchaseState != Purchase.PurchaseState.PURCHASED || p.isAcknowledged) return
    billing().acknowledgePurchase(AcknowledgePurchaseParams.newBuilder().setPurchaseToken(p.purchaseToken).build()) { }
  }

  private fun finishBuying(answer: (Promise) -> Unit) {
    val p = buying
    buying = null
    buyingId = null
    if (p != null) answer(p)
  }

  private fun onPurchases(result: BillingResult, purchases: List<Purchase>?) {
    when (result.responseCode) {
      BillingResponseCode.OK -> {
        purchases?.forEach { confirm(it) }
        val mine = purchases?.firstOrNull { p -> p.products.contains(buyingId) }
        if (mine != null) finishBuying { it.resolve(if (mine.purchaseState == Purchase.PurchaseState.PENDING) "pending" else "ok") }
        else finishBuying { it.resolve("unknown") }
        sendEvent("onChange", mapOf<String, Any>())
      }
      BillingResponseCode.USER_CANCELED -> finishBuying { it.resolve("cancelled") }
      BillingResponseCode.ITEM_ALREADY_OWNED -> {
        finishBuying { it.resolve("ok") }
        sendEvent("onChange", mapOf<String, Any>())
      }
      else -> finishBuying { it.reject(PurchaseFailedException()) }
    }
  }

  /* subscriptions and one-time products have to be asked for separately */
  private fun loadDetails(ids: List<String>, done: (List<ProductDetails>?) -> Unit) {
    val found = mutableListOf<ProductDetails>()
    var failed = false
    fun ask(types: List<String>) {
      val type = types.firstOrNull()
      if (type == null) { done(if (found.isEmpty() && failed) null else found); return }
      val list = ids.filter { isSubscription(it) == (type == ProductType.SUBS) }
        .map { QueryProductDetailsParams.Product.newBuilder().setProductId(it).setProductType(type).build() }
      if (list.isEmpty()) return ask(types.drop(1))
      billing().queryProductDetailsAsync(QueryProductDetailsParams.newBuilder().setProductList(list).build()) { result, answer ->
        main.post {
          if (ok(result)) answer.productDetailsList.forEach { found.add(it); details[it.productId] = it } else failed = true
          ask(types.drop(1))
        }
      }
    }
    ask(listOf(ProductType.SUBS, ProductType.INAPP))
  }

  private fun isSubscription(id: String) = id.endsWith(".monthly")

  /* the free-trial offer if Google says this person can have it, otherwise the plain monthly plan */
  private fun bestOffer(d: ProductDetails): ProductDetails.SubscriptionOfferDetails? {
    val offers = d.subscriptionOfferDetails ?: return null
    return offers.firstOrNull { o -> o.pricingPhases.pricingPhaseList.any { it.priceAmountMicros == 0L } }
      ?: offers.firstOrNull { it.offerId == null } ?: offers.firstOrNull()
  }

  private fun describe(d: ProductDetails): Map<String, Any>? {
    if (d.productType == ProductType.INAPP) {
      val price = d.oneTimePurchaseOfferDetails?.formattedPrice ?: return null
      return mapOf("id" to d.productId, "price" to price)
    }
    val phases = bestOffer(d)?.pricingPhases?.pricingPhaseList ?: return null
    val out = mutableMapOf<String, Any>("id" to d.productId, "price" to phases.last().formattedPrice)
    val free = phases.firstOrNull { it.priceAmountMicros == 0L }
    val m = free?.let { Regex("^P(\\d+)([DWMY])$").find(it.billingPeriod) }
    if (m != null) {
      out["trialUnit"] = mapOf("D" to "day", "W" to "week", "M" to "month", "Y" to "year").getValue(m.groupValues[2])
      out["trialValue"] = m.groupValues[1].toInt()
    }
    return out
  }

  /* null when Google Play can't answer, so a dropped connection never looks like "owns nothing" */
  private fun owned(done: (List<String>?) -> Unit) = connected { up ->
    if (!up) return@connected done(null)
    val ids = mutableListOf<String>()
    fun ask(types: List<String>) {
      val type = types.firstOrNull() ?: return done(ids)
      billing().queryPurchasesAsync(QueryPurchasesParams.newBuilder().setProductType(type).build()) { result, purchases ->
        main.post {
          if (!ok(result)) done(null)
          else {
            purchases.filter { it.purchaseState == Purchase.PurchaseState.PURCHASED }.forEach { confirm(it); ids.addAll(it.products) }
            ask(types.drop(1))
          }
        }
      }
    }
    ask(listOf(ProductType.SUBS, ProductType.INAPP))
  }

  override fun definition() = ModuleDefinition {
    Name("WbStore")
    Events("onChange")

    OnDestroy {
      main.post { client?.endConnection(); client = null }
    }

    AsyncFunction("products") { ids: List<String>, promise: Promise ->
      connected { up ->
        if (!up) return@connected promise.reject(StoreUnavailableException())
        loadDetails(ids) { list ->
          if (list == null) promise.reject(StoreUnavailableException()) else promise.resolve(list.mapNotNull { describe(it) })
        }
      }
    }.runOnQueue(Queues.MAIN)

    AsyncFunction("owned") { promise: Promise ->
      owned { ids -> if (ids == null) promise.reject(StoreUnavailableException()) else promise.resolve(ids) }
    }.runOnQueue(Queues.MAIN)

    /* A refunded one-time purchase disappears from Google Play's list. Nothing is reported when Google Play can't be reached. */
    AsyncFunction("revoked") { ids: List<String>, promise: Promise ->
      owned { have -> promise.resolve(if (have == null) listOf<String>() else ids.filter { !have.contains(it) }) }
    }.runOnQueue(Queues.MAIN)

    AsyncFunction("buy") { id: String, promise: Promise ->
      if (buying != null) { promise.resolve("cancelled"); return@AsyncFunction }
      buying = promise
      buyingId = id
      connected { up ->
        if (!up) return@connected finishBuying { it.reject(StoreUnavailableException()) }
        loadDetails(listOf(id)) { list ->
          val d = list?.firstOrNull()
          val activity = appContext.currentActivity
          if (d == null || activity == null) return@loadDetails finishBuying { it.reject(StoreUnavailableException()) }
          val product = BillingFlowParams.ProductDetailsParams.newBuilder().setProductDetails(d)
          if (d.productType == ProductType.SUBS) {
            val offer = bestOffer(d) ?: return@loadDetails finishBuying { it.reject(StoreUnavailableException()) }
            product.setOfferToken(offer.offerToken)
          }
          val started = billing().launchBillingFlow(activity, BillingFlowParams.newBuilder().setProductDetailsParamsList(listOf(product.build())).build())
          if (!ok(started)) onPurchases(started, null)
        }
      }
    }.runOnQueue(Queues.MAIN)

    AsyncFunction("restore") { promise: Promise ->
      owned { ids -> if (ids == null) promise.reject(StoreUnavailableException()) else promise.resolve(true) }
    }.runOnQueue(Queues.MAIN)

    /* Google's own rating prompt. Google Play decides whether it actually appears. */
    AsyncFunction("requestReview") { promise: Promise ->
      val activity = appContext.currentActivity
      if (activity == null) { promise.resolve(false); return@AsyncFunction }
      val manager = ReviewManagerFactory.create(activity)
      manager.requestReviewFlow().addOnCompleteListener { t ->
        if (t.isSuccessful) manager.launchReviewFlow(activity, t.result).addOnCompleteListener { promise.resolve(true) }
        else promise.resolve(false)
      }
    }.runOnQueue(Queues.MAIN)

    AsyncFunction("manage") { promise: Promise ->
      val uri = Uri.parse("https://play.google.com/store/account/subscriptions?package=" + context.packageName)
      context.startActivity(Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
      promise.resolve(true)
    }.runOnQueue(Queues.MAIN)
  }
}
