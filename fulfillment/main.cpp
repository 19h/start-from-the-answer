// Warehouse order quote. All amounts are whole cents, weights are grams.
#include "VMProtectSDK.h"
#include <cstdint>
#include <cstdio>
#include <iostream>
using U = uint64_t;
struct Line { U price, requested, stock, grams, eligible; };
struct Order { U count, member, express, remote, credit; Line lines[12]; };
struct Quote { U subtotal, savings, grams, backordered, freight, applied, due; };
extern "C" {
Order order{};
Quote quote{};
}
__attribute__((noinline,noclone)) void calculate() {
    VMProtectBeginUltra("fulfillment");
    U subtotal=0, savings=0, weight=0, missing=0;
    for (U i=0; i<order.count; ++i) {
        const Line &item=order.lines[i];
        U qty=item.requested;
        if (qty>item.stock) {
            missing+=qty-item.stock;
            qty=item.stock;
        }
        if (!qty) continue;
        U amount=qty*item.price;
        subtotal+=amount;
        weight+=qty*item.grams;
        // Mix-and-match offers are not stackable. Members save 1/8,
        // other customers get 1/16 on eligible lines of at least five.
        if (item.eligible) {
            if (order.member) savings+=(amount+4)>>3;
            else if (qty>=5) savings+=(amount+8)>>4;
        }
    }
    U net=subtotal-savings, freight=0;
    if (weight) {
        if (net<7500) freight=595;
        if (weight>2000) freight+=175*((weight-2000+999)/1000);
        if (order.express) freight+=995;
        if (order.remote) freight+=450;
    }
    U applied=order.credit;
    if (applied>net) applied=net; // Credit cannot pay freight.
    quote={subtotal,savings,weight,missing,freight,applied,net-applied+freight};
    VMProtectEnd();
    asm volatile("" ::: "memory");
}
int main() {
    if (!(std::cin>>order.count>>order.member>>order.express>>order.remote>>order.credit)
        || order.count>12 || order.member>1 || order.express>1 || order.remote>1 || order.credit>1000000000)
        return 2;
    for(U i=0;i<order.count;++i){
        auto &l=order.lines[i];
        if(!(std::cin>>l.price>>l.requested>>l.stock>>l.grams>>l.eligible)
           || !l.price || l.price>1000000 || !l.requested || l.requested>1000
           || l.stock>1000000 || !l.grams || l.grams>100000 || l.eligible>1) return 2;
    }
    calculate();
    std::cout<<"subtotal="<<quote.subtotal<<" savings="<<quote.savings
        <<" grams="<<quote.grams<<" backordered="<<quote.backordered
        <<" freight="<<quote.freight<<" applied="<<quote.applied<<" due="<<quote.due<<'\n';
}
