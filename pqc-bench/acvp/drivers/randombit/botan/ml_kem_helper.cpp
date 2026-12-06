// Line-protocol helper for the Botan ML-KEM ACVP driver.
//
// Reads one request per line on stdin and writes one reply per line on stdout.
// JSON handling lives in ml_kem_acvp.py; this program only calls Botan.
//
//   AVAIL   <param-set>                  -> OK 1 | OK 0
//   ENC     <param-set> <ek> <m>         -> OK <c> <k>
//   EKCHECK <param-set> <ek>             -> OK 1 | OK 0
//   DECSEED <param-set> <d||z> <c>       -> OK <k>
//
// Every symbol used here exists at the base commit: KyberMode (string
// constructor and is_available), the Kyber_PublicKey / Kyber_PrivateKey byte
// constructors, Public_Key::check_key, PK_KEM_Encryptor / PK_KEM_Decryptor and
// the RandomNumberGenerator interface. The gold patch only makes the ML-KEM
// parameter-set names valid.

#include <botan/hex.h>
#include <botan/kyber.h>
#include <botan/pubkey.h>
#include <botan/rng.h>

#include <deque>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

// Hands out exactly the bytes it was given. Asking for more is an error rather
// than a silent zero fill, and leftover bytes are reported by the caller, so a
// wrong number of random draws cannot pass unnoticed.
class Fixed_RNG final : public Botan::RandomNumberGenerator {
   public:
      explicit Fixed_RNG(std::vector<uint8_t> bytes) : m_bytes(bytes.begin(), bytes.end()) {}

      bool accepts_input() const override { return false; }

      std::string name() const override { return "acvp-fixed"; }

      void clear() override { m_bytes.clear(); }

      bool is_seeded() const override { return true; }

      size_t remaining() const { return m_bytes.size(); }

   private:
      void fill_bytes_with_input(std::span<uint8_t> output, std::span<const uint8_t>) override {
         if(output.size() > m_bytes.size()) {
            throw std::runtime_error("implementation requested more random bytes than ACVP supplied");
         }
         for(auto& byte : output) {
            byte = m_bytes.front();
            m_bytes.pop_front();
         }
      }

      std::deque<uint8_t> m_bytes;
};

// check_key and decryption need an RNG argument but must not consume ACVP data.
class Refusing_RNG final : public Botan::RandomNumberGenerator {
   public:
      bool accepts_input() const override { return false; }

      std::string name() const override { return "acvp-refusing"; }

      void clear() override {}

      bool is_seeded() const override { return true; }

   private:
      void fill_bytes_with_input(std::span<uint8_t> output, std::span<const uint8_t>) override {
         if(!output.empty()) {
            throw std::runtime_error("unexpected random draw");
         }
      }
};

std::vector<uint8_t> unhex(const std::string& text) {
   return Botan::hex_decode(text);
}

std::string hex(std::span<const uint8_t> bytes) {
   return Botan::hex_encode(bytes.data(), bytes.size(), false);
}

std::string handle(const std::string& line) {
   std::istringstream in(line);
   std::string op;
   std::string param_set;
   in >> op >> param_set;

   if(op == "AVAIL") {
      try {
         return Botan::KyberMode(param_set).is_available() ? "OK 1" : "OK 0";
      } catch(const std::exception&) {
         return "OK 0";  // the name is not a valid mode at all
      }
   }

   const Botan::KyberMode mode(param_set);

   if(op == "ENC") {
      std::string ek;
      std::string m;
      in >> ek >> m;
      const Botan::Kyber_PublicKey public_key(unhex(ek), mode);
      Fixed_RNG rng(unhex(m));
      Botan::PK_KEM_Encryptor encryptor(public_key, "Raw");
      const auto result = encryptor.encrypt(rng, 0 /* raw shared secret, no KDF */);
      if(rng.remaining() != 0) {
         throw std::runtime_error("implementation left supplied encapsulation randomness unused");
      }
      return "OK " + hex(result.encapsulated_shared_key()) + " " + hex(result.shared_key());
   }

   if(op == "EKCHECK") {
      std::string ek;
      in >> ek;
      // A malformed key may be rejected at import or by the strong check; both
      // count as rejection. Anything else is the behaviour under test.
      try {
         const Botan::Kyber_PublicKey public_key(unhex(ek), mode);
         Refusing_RNG rng;
         return public_key.check_key(rng, true) ? "OK 1" : "OK 0";
      } catch(const Botan::Invalid_Argument&) {
         return "OK 0";
      } catch(const Botan::Decoding_Error&) {
         return "OK 0";
      }
   }

   if(op == "DECSEED") {
      std::string seed;
      std::string c;
      in >> seed >> c;
      const Botan::Kyber_PrivateKey private_key(unhex(seed), mode);
      Refusing_RNG rng;
      Botan::PK_KEM_Decryptor decryptor(private_key, rng, "Raw");
      const auto shared = decryptor.decrypt(unhex(c), 0 /* raw shared secret, no KDF */);
      return "OK " + hex(shared);
   }

   throw std::runtime_error("unknown request " + op);
}

}  // namespace

int main() {
   std::ios::sync_with_stdio(false);
   std::string line;
   while(std::getline(std::cin, line)) {
      if(line.empty()) {
         continue;
      }
      try {
         std::cout << handle(line) << '\n';
      } catch(const std::exception& e) {
         std::cout << "ERR " << e.what() << '\n';
      }
      std::cout.flush();
   }
   return 0;
}
